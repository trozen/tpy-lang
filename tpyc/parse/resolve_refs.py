"""Parser-output ref resolution walker.

Resolves every `TypeRefNode` the parser emitted at annotation sites to a
concrete `TpyType`, in place on the `TpyModule`.  Runs once per module
(between import canonicalization and sema) and leaves the AST with
TpyType invariants (`map_inner_types`, `isinstance` against structural
classes, etc.) everywhere.

Covers every module-level annotation site: type aliases, top-level
`TpyVarDecl`, function / overload-group signatures, type-parameter
bounds, record fields / bases / methods / self, protocol fields and
method signatures, and expression-level type uses inside bodies.
Nested-def signatures resolve with their enclosing body, under its
type-param scope. Macro-fragment functions are resolved eagerly at parse
time (`parser._finalize_function_refs` / `_parse_method`).

The walker uses `module.resolver` (a `TypeResolver` constructed by the
parser) as the only authority for name binding.  Field-default
inference for class-body `name = expr` assignments reuses the resolver
for record lookups, so no sema context is needed.
"""
from __future__ import annotations

import heapq
from typing import TYPE_CHECKING

from ..typesys import (
    TpyType, NominalType, ReadonlyType, UnionType, VOID, TypeParamKind,
    TypeAliasInfo,
    BIGINT, FLOAT, STR,
)
from ..typesys import _contains_self_reference
from .nodes import (
    TpyModule, TpyVarDecl, TpyCall, TpyMethodCall, TpyNestedDef,
    TpyTypeRef, TpyUnionRef, TpyCallableRef, TpyLiteralRef,
    TpyInferFromDefaultRef, ParseError, ResolutionFailure,
    TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral, TpyName,
    SourceLocation, TpyLambda, name_path,
)
from .type_resolver import _FIXED_INT_MAP
from .imports import EvalKind
from ..diagnostics import SemanticError
from ..scc import strongly_connected_components

if TYPE_CHECKING:
    from .nodes import TpyExpr, TpyFunction
    from .type_resolver import TypeResolver

_REF_TYPES = (TpyTypeRef, TpyUnionRef, TpyCallableRef, TpyLiteralRef)

# The positions a `_` is refused at, named in the refusal: no value comes
# with them to deduce its type from.
_PARAMETER = "a parameter"
_RETURN = "a return type"


def _decl_hole_position(has_value: bool) -> str | None:
    """The position `admit_holes` refuses a `_` at in a declaration's
    annotation: none when the declaration has a value to fill it."""
    return None if has_value else "a variable without a value"


def promote_bare_nominals(typ: TpyType, registry) -> TpyType:
    """Return `typ` with every bare `NominalType` whose short name
    resolves in `registry` replaced by its qname-bearing counterpart.
    Recurses into structural wrappers.  Closes the bridge from macro-
    emitted `types.named("Foo")` placeholders to the strict-equality
    NominalType identity sema/codegen downstream relies on.
    """
    if isinstance(typ, NominalType) and typ._module_qname is None:
        info = registry.get_record(typ.name)
        if info is not None:
            qname = info.qualified_name()
            if qname:
                typ = NominalType(
                    typ.name, typ.type_args, typ.is_protocol,
                    qname, typ.is_dynamic_protocol,
                )
    return typ.map_inner_types(lambda t: promote_bare_nominals(t, registry))


def _infer_field_type_from_default(
    expr: 'TpyExpr | None', resolver: 'TypeResolver',
) -> TpyType | None:
    """Infer a field type from its default-value expression.

    Handles:
      - int / float / str literals -> BIGINT / FLOAT / STR.
      - Fixed-int constructor calls (`int32(...)`, ...) -> the matching
        singleton.
      - `int()` / `float()` -> BIGINT / FLOAT.
      - Calls to a resolvable record / protocol / enum name or dotted
        type path (same-module, imported via the canonicalized import
        table, `m.Outer.Inner(...)`) -> qname-bearing NominalType.

    Returns None if the expression does not match any recognised form;
    the caller raises "Cannot infer type for field 'X'".
    """
    if expr is None:
        return None
    if isinstance(expr, TpyIntLiteral):
        return BIGINT
    if isinstance(expr, TpyFloatLiteral):
        return FLOAT
    if isinstance(expr, TpyStrLiteral):
        return STR
    type_name = _callee_path(expr)
    if type_name is None:
        return None
    if "." in type_name:
        return resolver.type_path(type_name)
    if (fixed_int := _FIXED_INT_MAP.get(type_name)) is not None:
        return fixed_int
    if type_name == "int":
        return BIGINT
    if type_name == "float":
        return FLOAT
    # Route through the resolver: it consults both the parser's
    # registry (same-module records) and the canonicalized import
    # table (cross-module records), minting `_module_qname` uniformly.
    try:
        resolved = resolver.resolve(TpyTypeRef(type_name))
    except (ParseError, ResolutionFailure):
        return None
    if isinstance(resolved, NominalType):
        return resolved
    return None


def _callee_path(expr: 'TpyExpr') -> str | None:
    """The dotted name a call's callee spells (`Foo`, `m.Outer.Inner`), or
    None for any other callee."""
    if isinstance(expr, TpyCall):
        return expr.func.name if isinstance(expr.func, TpyName) else None
    if not isinstance(expr, TpyMethodCall):
        return None
    path = name_path(expr.obj)
    return ".".join((*path, expr.method)) if path is not None else None


def _func_scope(func):
    """Build a `{name: TypeParamKind}` scope dict for a TpyFunction or
    `None` if it has no type params."""
    if not func.type_params:
        return None
    kinds = func.type_param_kinds
    return {
        name: (kinds[i] if i < len(kinds) else TypeParamKind.TYPE)
        for i, name in enumerate(func.type_params)
    }


def _record_scope(record):
    if not record.type_params:
        return None
    kinds = record.type_param_kinds
    return {
        name: (kinds[i] if i < len(kinds) else TypeParamKind.TYPE)
        for i, name in enumerate(record.type_params)
    }


def _merged_method_scope(record_scope, method):
    """Record type params + method type params, method-level wins on collision."""
    if not method.type_params:
        return record_scope
    merged = dict(record_scope) if record_scope else {}
    method_kinds = method.type_param_kinds
    for i, name in enumerate(method.type_params):
        kind = method_kinds[i] if i < len(method_kinds) else TypeParamKind.TYPE
        merged[name] = kind
    return merged


def _resolve_value_position(resolver, t, scope=None, *, pending_alias=None):
    """Resolve a value-bearing annotation slot.

    Every annotation slot except the function-return slot is a value
    position, so bare `None` lowers to NoneType -> std::monostate.
    Used at function params / varargs / kwargs / self / fields / bases /
    bounds / local variables / type-alias bodies / call-site type args.
    Non-ref inputs pass through unchanged.
    """
    if isinstance(t, _REF_TYPES):
        return resolver.resolve(t, scope, pending_alias=pending_alias, is_type_arg=True)
    return t


def _resolve_return_slot(resolver, t, scope=None):
    """Resolve a function-return slot.

    Bare `None` stays VoidType -> `void` (the function-returns-nothing
    semantic) -- distinct from `None` at value-bearing slots (handled
    by `_resolve_value_position`). The parser emits `None` for an
    absent return annotation; substitute VOID so downstream readers
    see a concrete TpyType.
    """
    if t is None:
        return VOID
    if isinstance(t, _REF_TYPES):
        return resolver.resolve(t, scope)
    return t


def resolve_method_body_refs(method, record, resolver, *, promote_registry=None) -> None:
    """Resolve all TypeRefNodes in a record method's body (TpyVarDecl
    annotations, `TpyCall.call_type`, `TpyCall.type_args`,
    `TpyMethodCall.type_args`).

    Called by sema's `register_record` after `_apply_class_macros` so
    macro-added methods get the same treatment source-defined methods
    received during the module-level `resolve_refs` walk.  Idempotent:
    already-resolved sites fall through the walker's isinstance checks
    unchanged.

    `promote_registry` (optional) is consulted to promote bare
    `NominalType` placeholders left behind by `types.named(...)` macro
    calls.  Callers from sema pass `ctx.registry` so imported records
    are visible.
    """
    scope = _merged_method_scope(_record_scope(record), method)
    _walk_body(method.body, scope, resolver, promote_registry=promote_registry)


def _resolve_signature(func: TpyFunction, resolver: TypeResolver,
                       scope: dict[str, TypeParamKind] | None) -> None:
    """Resolve a function's parameter / return / *args / **kwargs refs in
    place under `scope`; already-resolved slots pass through."""
    with resolver.hole_position(_PARAMETER):
        func.params = [(n, _resolve_value_position(resolver, t, scope))
                       for (n, t) in func.params]
        if func.vararg_type is not None:
            func.vararg_type = _resolve_value_position(
                resolver, func.vararg_type, scope)
        if func.kwarg_type is not None:
            func.kwarg_type = _resolve_value_position(
                resolver, func.kwarg_type, scope)
    with resolver.hole_position(_RETURN):
        func.return_type = _resolve_return_slot(
            resolver, func.return_type, scope)


def _walk_body(stmts, call_scope, resolver, *, promote_registry=None):
    """Body walker extracted so both `resolve_refs` and
    `resolve_method_body_refs` share the same traversal.

    `promote_registry`, when provided, is used to upgrade bare
    `NominalType("Foo")` placeholders (left behind by macro-emitted
    `types.named("Foo")`) to their qname-bearing counterparts so
    strict `NominalType` equality holds downstream.
    """
    for stmt in stmts:
        if isinstance(stmt, TpyVarDecl) and stmt.type is not None:
            if isinstance(stmt.type, _REF_TYPES):
                # A local `Final` is refused where its finality is checked.
                stmt.type, stmt.written_annotation = resolver.resolve_declared(
                    stmt.type, call_scope, class_body=False,
                    position=_decl_hole_position(stmt.init is not None))
            elif promote_registry is not None:
                # Only promote bare NominalTypes when sema explicitly
                # asks (post-macro-deps pass).  Parse-time walks use
                # `promote_registry=None` so we don't traverse every
                # already-resolved type on every module-level walk.
                stmt.type = promote_bare_nominals(stmt.type, promote_registry)
        for expr in stmt.exprs():
            _walk_expr_calls(expr, call_scope, resolver)
        for body in stmt.sub_bodies():
            _walk_body(body, call_scope, resolver, promote_registry=promote_registry)
        # TpyNestedDef inherits `sub_bodies() -> []` from TpyStmt, so the
        # loop above is a no-op for nested defs -- the body must be
        # walked here explicitly, under the nested function's own scope.
        if isinstance(stmt, TpyNestedDef):
            _resolve_signature(stmt.func, resolver, call_scope)
            nested_scope = _func_scope(stmt.func) or call_scope
            _walk_body(stmt.func.body, nested_scope, resolver, promote_registry=promote_registry)


def _walk_expr_calls(expr, call_scope, resolver):
    if isinstance(expr, TpyCall):
        if isinstance(expr.call_type, _REF_TYPES):
            # Parser catches structural errors at parse time; here we
            # catch name-resolution errors silently to match pre-flip
            # behaviour (sema falls back to type_args / subscript_callee
            # when the name isn't a type).
            try:
                expr.call_type = resolver.resolve(expr.call_type, call_scope)
            except ParseError:
                expr.call_type = None
        _walk_type_args(expr, call_scope, resolver)
    elif isinstance(expr, TpyMethodCall):
        _walk_type_args(expr, call_scope, resolver)
    elif isinstance(expr, TpyLambda):
        # children() hides a lambda body from scope-sensitive walks, but the
        # types written in it resolve in the enclosing scope like any other.
        _walk_expr_calls(expr.body, call_scope, resolver)
    for child in expr.children():
        _walk_expr_calls(child, call_scope, resolver)


def _walk_type_args(expr, call_scope, resolver):
    """Resolve TypeRefNode elements in expr.type_args.  On any element
    failure, drop the whole tuple and propagate the error message
    through `type_args_parse_error` so sema's generic-call validator
    reports it."""
    if not expr.type_args:
        return
    new_args = []
    for ta in expr.type_args:
        if isinstance(ta, _REF_TYPES):
            try:
                # `f[_](x)` is no ref (the parser leaves the argument to
                # inference); a `_` nested in one is not deduced yet.
                with resolver.hole_position(
                        "a type nested in a call's type argument"):
                    new_args.append(
                        _resolve_value_position(resolver, ta, call_scope))
            except ParseError as e:
                expr.type_args = ()
                if expr.type_args_parse_error is None:
                    expr.type_args_parse_error = e.message
                return
        else:
            new_args.append(ta)
    expr.type_args = tuple(new_args)

def resolve_refs(module: TpyModule) -> None:
    """Resolve every TypeRefNode in `module` to TpyType in place.

    `TpyInferFromDefaultRef` field markers (class-body `name = expr`
    without a type annotation) are handled inline via
    `_infer_field_type_from_default`; it returns a TpyType or None,
    the latter triggering a "Cannot infer type" SemanticError at the
    field's loc.
    """
    resolver = module.resolver
    if resolver is None:
        raise SemanticError(
            "TypeRefNode encountered but no parser resolver is attached "
            "(module was not produced by the current-phase Parser)"
        )

    # When CPython evaluates each position at import: a base and a
    # protocol parent always, an annotation before 3.14 unless the module
    # defers them; `type` alias values, bounds and bodies never.
    annotation_kind = (EvalKind.LAZY if module.future_annotations
                       else EvalKind.ANNOTATION)

    # Resolver-bound thin wrappers so the internal callsites below stay
    # terse; the policy lives on the module-level helpers
    # `_resolve_value_position` / `_resolve_return_slot`.
    def _resolve(t, scope=None):
        return _resolve_value_position(resolver, t, scope)

    def _annotation(t, scope=None):
        with resolver.evaluated(annotation_kind):
            return _resolve_value_position(resolver, t, scope)

    def _resolve_return_type(t, scope=None):
        with resolver.evaluated(annotation_kind):
            return _resolve_return_slot(resolver, t, scope)

    # A bound may name a protocol (`T: Comparable`) or an enclosing/sibling
    # type param (`U: T` -- a subtype bound for representational coercion).
    # Resolve under the owner's type-param scope so the latter becomes a
    # TypeParamRef rather than failing as an unknown type.
    def _resolve_bounds(bounds, scope=None):
        if not bounds:
            return bounds
        with resolver.hole_position("a type parameter bound"):
            return {name: _resolve(t, scope) for name, t in bounds.items()}

    # Type alias RHS: resolve each `type` statement after the aliases its
    # body names (`_aliases_by_dependency`), passing `pending_alias=alias_name` to the
    # resolver so same-body self-references produce a placeholder.
    # Register each resolved alias in the registry immediately so the
    # aliases resolved after it find it by name.  Recursive unions are detected post-
    # resolution.
    resolver.local_alias_names = frozenset(module.type_aliases)
    if module.type_aliases:
        resolved_aliases: 'dict[str, tuple[TpyType, SourceLocation | None, list[str], list[TypeParamKind]]]' = {}
        alias_names = list(module.type_aliases)
        positions = {name: i for i, name in enumerate(alias_names)}
        for alias_name in _aliases_by_dependency(
                module.type_aliases, module.alias_eval_kinds):
            entry = module.type_aliases[alias_name]
            alias_ref, alias_loc, alias_type_params, alias_type_param_kinds = entry
            # Generic-alias scope: bind `T` (etc.) so the body resolves
            # `T` to a TypeParamRef instead of failing with an
            # "Unknown type: T" error.  Empty scope for non-generic aliases.
            alias_scope = (
                dict(zip(alias_type_params, alias_type_param_kinds))
                if alias_type_params else None
            )
            # An assignment alias's body is evaluated at once: the aliases
            # declared after it are not visible to it, whatever the order.
            later = (frozenset(alias_names[positions[alias_name] + 1:])
                     if module.alias_eval_kinds.get(alias_name) is EvalKind.EAGER
                     else frozenset())
            with resolver.hole_position("a type alias"), \
                    resolver.hiding_aliases(later):
                alias_type = _resolve_value_position(
                    resolver, alias_ref, alias_scope, pending_alias=alias_name)
            # Tag self-referential aliases as recursive; the indirection
            # check itself runs later in sema (`_validate_recursive_union_paths`)
            # so it can see same-module RecordInfo / TypeDef entries that
            # `register_records_and_protocols` hasn't attached yet.
            #
            # A self-referential alias (generic or not) must use a union form
            # so the compiler can emit a variant-backed wrapper struct. Bare
            # non-union self-recursion (`type Foo = list[Foo]`,
            # `type Bag[T] = list[Bag[T]]`, or `type Outer = Pair[Outer]` where
            # Pair's substitution reintroduces the self-reference) has no
            # wrapper-struct path and would emit ill-formed C++
            # (`using Foo = std::vector<Foo>;` with Foo incomplete). Reject it
            # cleanly at parse-resolution.
            if _contains_self_reference(alias_type, alias_name):
                if isinstance(alias_type, UnionType):
                    module.recursive_union_names.add(alias_name)
                else:
                    raise ParseError(
                        f"Recursive type alias '{alias_name}' must use a "
                        f"union form (e.g. `type {alias_name} = SomeBaseType "
                        f"| list[{alias_name}]`) so the compiler can emit a "
                        f"wrapper struct. Bare non-union self-recursion "
                        f"(`type {alias_name} = list[{alias_name}]`) is not "
                        f"supported.",
                        loc=alias_loc,
                    )
            # Pass the full TypeAliasInfo so generic-alias use sites
            # (which run after this loop) can detect type_params via
            # `get_type_alias_info` and emit the v1 placeholder error.
            alias_info = TypeAliasInfo(
                body=alias_type,
                type_params=list(alias_type_params),
                type_param_kinds=list(alias_type_param_kinds),
                loc=alias_loc,
                is_recursive=alias_name in module.recursive_union_names,
            )
            resolver.registry.register_type_alias(
                alias_name, alias_type, info=alias_info,
            )
            resolved_aliases[alias_name] = (alias_type, alias_loc, alias_type_params, alias_type_param_kinds)
        module.type_aliases = {name: resolved_aliases[name]
                               for name in module.type_aliases}

    # Top-level functions (methods are resolved in the record loop
    # below; nested defs with the body walk at the end).
    for func in module.functions:
        scope = _func_scope(func)
        with resolver.evaluated(annotation_kind):
            _resolve_signature(func, resolver, scope)
        func.type_param_bounds = _resolve_bounds(func.type_param_bounds, scope)

    # All records (including nested) -- fields, methods, bases.  Record
    # methods use a merged scope (record type params + method type
    # params) when resolving param / return / vararg refs; self is also
    # resolved here so `method_expansion` sees TpyType.  Bases resolve
    # here too, so sema's own class-body validation runs after any
    # base-resolution error would surface.
    for record in module.all_records():
        scope = _record_scope(record)
        record.type_param_bounds = _resolve_bounds(record.type_param_bounds, scope)
        with resolver.evaluated(EvalKind.EAGER), \
                resolver.hole_position("a base class"):
            record.bases = [_resolve(b, scope) for b in record.bases]
        for fld in record.fields:
            if isinstance(fld.type, TpyInferFromDefaultRef):
                # Parser emits this marker for bare `name = expr`
                # class-body assignments; infer from the parsed default
                # expression, raising only on genuine failure.
                # The default's read is checked where sema resolves it.
                inferred = _infer_field_type_from_default(
                    fld.default_expr, resolver)
                if inferred is None:
                    raise SemanticError(
                        f"Cannot infer type for field '{fld.name}'",
                        loc=fld.type.loc,
                    )
                fld.type = inferred
            elif isinstance(fld.type, _REF_TYPES):
                # A class constant without a value is refused where the
                # class body's constants are partitioned.
                with resolver.evaluated(annotation_kind):
                    fld.type, written = resolver.resolve_declared(
                        fld.type, scope, class_body=True,
                        position=(None if fld.default_expr is not None
                                  else "a field without a default"))
                if written is not None:
                    record.written_annotations[fld.name] = written
        for method in record.methods:
            method_scope = _merged_method_scope(scope, method)
            with resolver.hole_position(_PARAMETER):
                method.params = [(n, _annotation(t, method_scope)) for (n, t) in method.params]
                if method.vararg_type is not None:
                    method.vararg_type = _annotation(method.vararg_type, method_scope)
                if method.self_annotation is not None:
                    method.self_annotation = _annotation(method.self_annotation, method_scope)
                if method.kwarg_type is not None:
                    method.kwarg_type = _annotation(method.kwarg_type, method_scope)
            with resolver.hole_position(_RETURN):
                method.return_type = _resolve_return_type(method.return_type, method_scope)
            method.type_param_bounds = _resolve_bounds(method.type_param_bounds, method_scope)

    # Protocol MethodSignatures + field types: resolve under the
    # protocol's own type-param scope.
    for protocol in module.protocols:
        scope = _record_scope(protocol)
        protocol.type_param_bounds = _resolve_bounds(protocol.type_param_bounds, scope)
        with resolver.evaluated(EvalKind.EAGER), \
                resolver.hole_position("a base protocol"):
            protocol.parent_protocols = [
                _resolve(p, scope) for p in protocol.parent_protocols
            ]
        with resolver.hole_position("a protocol field"):
            protocol.fields = [
                (fname, _annotation(ftype, scope)) for fname, ftype in protocol.fields
            ]
        for msig in protocol.methods:
            with resolver.hole_position(_PARAMETER):
                msig.params = [(n, _annotation(t, scope)) for (n, t) in msig.params]
            with resolver.hole_position(_RETURN):
                msig.return_type = _resolve_return_type(msig.return_type, scope)
            if msig.self_annotation is not None:
                # Only a readonly one is kept, for registration to refuse
                # (`refuse_readonly_self_requirement`): the others are the
                # receiver every requirement takes.
                with resolver.hole_position(_PARAMETER):
                    resolved = _annotation(msig.self_annotation, scope)
                msig.self_annotation_loc = (
                    getattr(msig.self_annotation, "loc", None) or protocol.loc)
                msig.self_annotation = (resolved if isinstance(
                    resolved, ReadonlyType) else None)

    # Top-level TpyVarDecls
    for stmt in module.top_level_stmts:
        if isinstance(stmt, TpyVarDecl) and isinstance(stmt.type, _REF_TYPES):
            with resolver.evaluated(annotation_kind):
                stmt.type, stmt.written_annotation = resolver.resolve_declared(
                    stmt.type, None, class_body=False,
                    position=_decl_hole_position(stmt.init is not None))

    # Resolve body-level type refs: in-body `TpyVarDecl.type`
    # annotations, `TpyCall.call_type`, `TpyCall.type_args`,
    # `TpyMethodCall.type_args`.  Shared walker with
    # `resolve_method_body_refs` (used for macro-added methods).
    for func in module.functions:
        _walk_body(func.body, _func_scope(func), resolver)
    for record in module.all_records():
        rscope = _record_scope(record)
        for method in record.methods:
            _walk_body(method.body, _merged_method_scope(rscope, method), resolver)
    _walk_body(module.top_level_stmts, None, resolver)


def _alias_ref_names(ref: object) -> set[str]:
    """The names a type alias body spells, at any depth."""
    if isinstance(ref, TpyTypeRef):
        names = {ref.name}
        for arg in ref.args:
            names |= _alias_ref_names(arg)
        return names
    if isinstance(ref, TpyUnionRef):
        return set().union(*(_alias_ref_names(m) for m in ref.members))
    if isinstance(ref, TpyCallableRef):
        names = _alias_ref_names(ref.return_type)
        for param in ref.params:
            names |= _alias_ref_names(param)
        return names
    return set()


def _aliases_by_dependency(aliases: dict,
                           eval_kinds: 'dict[str, EvalKind]') -> list[str]:
    """Alias names with each `type` statement after the aliases its body
    names, so a body naming an alias declared after it gets that alias's
    type (as one declared before it does) rather than a placeholder named
    after it. An assignment alias, whose body CPython evaluates at once,
    waits only for aliases declared before it (the resolve loop hides the
    later ones from it). Declaration order otherwise, and within a cycle."""
    position = {name: i for i, name in enumerate(aliases)}
    eager = {name for name in aliases if eval_kinds.get(name) is EvalKind.EAGER}

    def deps(name: str) -> list[str]:
        ref, _loc, type_params, _kinds = aliases[name]
        named = {d for d in _alias_ref_names(ref) - set(type_params)
                 if d in position and d != name}
        if name in eager:
            named = {d for d in named if position[d] < position[name]}
        return sorted(named, key=position.__getitem__)

    # Condense the cycles, then take the earliest-declared ready component
    # each time, so aliases that do not wait on each other keep declaration
    # order (and so does the first error among them).
    components = [sorted(c, key=position.__getitem__)
                  for c in strongly_connected_components(aliases, deps)]
    owner = {name: i for i, c in enumerate(components) for name in c}
    waiting = [0] * len(components)
    dependents: list[list[int]] = [[] for _ in components]
    for i, component in enumerate(components):
        for dep_owner in {owner[d] for name in component for d in deps(name)} - {i}:
            waiting[i] += 1
            dependents[dep_owner].append(i)
    ready = [(position[c[0]], i) for i, c in enumerate(components) if not waiting[i]]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        _, i = heapq.heappop(ready)
        order.extend(components[i])
        for j in dependents[i]:
            waiting[j] -= 1
            if not waiting[j]:
                heapq.heappush(ready, (position[components[j][0]], j))
    return order
