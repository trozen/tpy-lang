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
type-param scope. A body ref that does not resolve here stays as written
until `resolve_body_refs`, the strict walk over the expanded bodies when
the import component closes. Macro-fragment functions are resolved eagerly at parse
time (`parser._finalize_function_refs` / `_parse_method`).

The walker uses `module.resolver` (a `TypeResolver` constructed by the
parser) as the only authority for name binding.  Field-default
inference for class-body `name = expr` assignments reuses the resolver
for record lookups, so no sema context is needed.
"""
from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING

from ..typesys import (
    TpyType, NominalType, ReadonlyType, OwnType, AutoOwnType, VOID, TypeParamKind,
    BIGINT, FLOAT, STR, contains_hole, hole_needs_value_message,
)
from .nodes import (
    TpyModule, TpyVarDecl, TpyCall, TpyMethodCall, TpyNestedDef,
    TpyTypeRef, TpyUnionRef, TpyCallableRef, TpyLiteralRef,
    TpyInferFromDefaultRef, IntSlotRefusal, ParseError, ResolutionFailure,
    TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral, TpyName,
    TpyLambda, SourceLocation, name_path, visible_type_params,
)
from .imports import EvalKind
from ..diagnostics import SemanticError
from ..compilation_context import get_current_compiler

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from .nodes import TpyExpr, TpyFunction, TpyRecord, TpyStmt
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
      - `int()` / `float()` -> the class the name resolves to (an import
        may rebind either name).
      - Calls to a resolvable class (a fixed-int one included, under any
        name it is imported as), protocol or enum name or dotted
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
    type_name = callee_path(expr)
    if type_name is None:
        return None
    if "." in type_name:
        return resolver.type_path(type_name)
    # Route through the resolver: it consults both the parser's
    # registry (same-module records) and the canonicalized import
    # table (cross-module records), minting `_module_qname` uniformly --
    # `int` / `float` included, which an import may rebind.
    try:
        resolved = resolver.resolve(TpyTypeRef(type_name))
    except (ParseError, ResolutionFailure):
        return None
    if isinstance(resolved, NominalType):
        return resolved
    return None


def callee_path(expr: 'TpyExpr') -> str | None:
    """The dotted name a call's callee spells (`Foo`, `m.Outer.Inner`), or
    None for any other callee."""
    if isinstance(expr, TpyCall):
        return expr.func.name if isinstance(expr.func, TpyName) else None
    if not isinstance(expr, TpyMethodCall):
        return None
    path = name_path(expr.obj)
    return ".".join((*path, expr.method)) if path is not None else None


def _resolve_value_position(resolver, t, scope=None):
    """Resolve a value-bearing annotation slot.

    Every annotation slot except the function-return slot is a value
    position, so bare `None` lowers to NoneType -> std::monostate.
    Used at function params / varargs / kwargs / self / fields / bases /
    bounds / local variables / type-alias bodies / call-site type args.
    Non-ref inputs pass through unchanged.
    """
    if isinstance(t, _REF_TYPES):
        return resolver.resolve(t, scope, is_type_arg=True)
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
    scope = visible_type_params(record, method)
    _walk_body(method.body, scope, resolver, promote_registry=promote_registry)


def _resolve_signature(func: TpyFunction, resolver: TypeResolver,
                       scope: dict[str, TypeParamKind] | None, *,
                       strict: bool = True) -> None:
    """Resolve a function's parameter / return / *args / **kwargs refs in
    place under `scope`; already-resolved slots pass through. Not
    `strict`, a slot that does not resolve stays as written."""
    def slot(resolve: 'Callable[..., TpyType]', t: object) -> object:
        if strict:
            return resolve(resolver, t, scope)
        try:
            return resolve(resolver, t, scope)
        except (ParseError, SemanticError):
            return t

    with resolver.hole_position(_PARAMETER):
        func.params = [(n, slot(_resolve_value_position, t))
                       for (n, t) in func.params]
        if func.vararg_type is not None:
            func.vararg_type = slot(_resolve_value_position, func.vararg_type)
        if func.kwarg_type is not None:
            func.kwarg_type = slot(_resolve_value_position, func.kwarg_type)
    with resolver.hole_position(_RETURN):
        func.return_type = slot(_resolve_return_slot, func.return_type)


def _walk_body(stmts, call_scope, resolver, *, promote_registry=None,
               strict=False, finalize=None):
    """Body walker extracted so both `resolve_refs` and
    `resolve_method_body_refs` share the same traversal.

    Not `strict` (every walk before the import component closes), a ref
    that does not resolve stays as written: a function macro may still
    discard the line, or the ref may name what only the expanded module
    or the body's own scope binds. The one `strict` walk
    (`resolve_body_refs`) runs on the expanded bodies and reports it;
    `finalize` then applies to each annotation that walk meets, a lenient
    walk's resolved one included (an emitted body walked after the module's
    alias pass).

    `promote_registry`, when provided, is used to upgrade bare
    `NominalType("Foo")` placeholders (left behind by macro-emitted
    `types.named("Foo")`) to their qname-bearing counterparts so
    strict `NominalType` equality holds downstream.
    """
    for stmt in stmts:
        if isinstance(stmt, TpyVarDecl) and stmt.type is not None:
            if isinstance(stmt.type, _REF_TYPES):
                try:
                    # A local `Final` is refused where its finality is checked.
                    typ, written = resolver.resolve_declared(
                        stmt.type, call_scope, class_body=False,
                        position=_decl_hole_position(stmt.init is not None))
                except (ParseError, SemanticError):
                    if strict:
                        raise
                else:
                    stmt.type = finalize(typ) if finalize is not None else typ
                    stmt.written_annotation = written
            elif promote_registry is not None:
                # Only promote bare NominalTypes when sema explicitly
                # asks (post-macro-deps pass).  Parse-time walks use
                # `promote_registry=None` so we don't traverse every
                # already-resolved type on every module-level walk.
                stmt.type = promote_bare_nominals(stmt.type, promote_registry)
            elif finalize is not None:
                stmt.type = finalize(stmt.type)
        for expr in stmt.exprs():
            _walk_expr_calls(expr, call_scope, resolver, strict=strict)
        for body in stmt.sub_bodies():
            _walk_body(body, call_scope, resolver, promote_registry=promote_registry,
                       strict=strict, finalize=finalize)
        # TpyNestedDef inherits `sub_bodies() -> []` from TpyStmt, so the
        # loop above is a no-op for nested defs -- the body must be
        # walked here explicitly, under the nested function's own scope.
        if isinstance(stmt, TpyNestedDef):
            func = stmt.func
            _resolve_signature(func, resolver, call_scope, strict=strict)
            _walk_defaults(func.defaults, call_scope, resolver, strict=strict)
            if finalize is not None:
                func.params = [(n, finalize(t)) for n, t in func.params]
                for attr in ("vararg_type", "kwarg_type", "return_type"):
                    if getattr(func, attr) is not None:
                        setattr(func, attr, finalize(getattr(func, attr)))
            nested_scope = visible_type_params(call_scope, func)
            _walk_body(func.body, nested_scope, resolver, promote_registry=promote_registry,
                       strict=strict, finalize=finalize)


def _walk_expr_calls(expr, call_scope, resolver, *, strict=False):
    if isinstance(expr, TpyCall):
        if isinstance(expr.call_type, _REF_TYPES):
            # Only a module-level name is known here to be a type; for any
            # other callee sema reads `type_args` or `subscript_callee`.
            try:
                with resolver.admit_holes(class_body=False, position=None):
                    written = resolver.resolve(expr.call_type, call_scope)
                if not contains_hole(written):
                    expr.call_type = written
                elif strict:
                    expr.call_type = None
                    if expr.type_args_parse_error is not None:
                        # `Array[_, 3]()`: the slot may give the type.
                        expr.type_args = (None,)
                        expr.type_args_parse_error = hole_needs_value_message(
                            "this position")
            except ParseError as e:
                if strict:
                    expr.call_type = None
                    if resolver.non_type_refusal(expr.func_name) is None:
                        expr.type_args_parse_error = e.message
                        if isinstance(e, IntSlotRefusal) and None not in expr.type_args:
                            expr.type_args = ()  # `_walk_type_args` would say it is no type
            except SemanticError:
                if strict:
                    raise
        _walk_type_args(expr, call_scope, resolver, strict=strict)
    elif isinstance(expr, TpyMethodCall):
        # One that does not resolve is reported through its `type_args`.
        with suppress(ParseError, SemanticError):
            expr.receiver_type = _resolve_value_position(
                resolver, expr.receiver_type, call_scope)
        _walk_type_args(expr, call_scope, resolver, strict=strict)
    elif isinstance(expr, TpyLambda):
        # children() hides a lambda body from scope-sensitive walks, but the
        # types written in it resolve in the enclosing scope like any other.
        _walk_expr_calls(expr.body, call_scope, resolver, strict=strict)
    for child in expr.children():
        _walk_expr_calls(child, call_scope, resolver, strict=strict)


def _walk_defaults(defaults: 'Iterable[TpyExpr | None]',
                   scope: dict[str, TypeParamKind] | None,
                   resolver: TypeResolver, *, strict: bool = True) -> None:
    """The calls in written defaults: strict with the signature, since a
    default is judged before the strict walk of the bodies."""
    for default in filter(None, defaults):
        _walk_expr_calls(default, scope, resolver, strict=strict)


def _walk_type_args(expr, call_scope, resolver, *, strict=False):
    """Resolve TypeRefNode elements in expr.type_args.  On any element
    failure, `strict` drops the whole tuple and keeps the error message in
    `type_args_parse_error`, which `CallAnalyzer.analyze_call` or a method
    call's route in `MethodAnalyzer` reports. Otherwise it stays as written."""
    if not expr.type_args:
        return
    try:
        # `f[_](x)` is no ref (the parser leaves the argument to
        # inference); a `_` nested in one is not deduced yet.
        with resolver.hole_position("a type nested in a call's type argument"):
            expr.type_args = tuple(
                _resolve_value_position(resolver, ta, call_scope)
                for ta in expr.type_args)
    except ParseError as e:
        if strict:
            expr.type_args = ()
            expr.type_args_parse_error = e.message
    except SemanticError:
        if strict:
            raise


def _walk_module_bodies(module: TpyModule, resolver: 'TypeResolver', *,
                        strict: bool,
                        finalize: 'Callable[[TpyType], TpyType] | None' = None
                        ) -> None:
    for func in module.functions:
        _walk_body(func.body, visible_type_params(func), resolver,
                   strict=strict, finalize=finalize)
    for record in module.all_records():
        for method in record.methods:
            _walk_body(method.body, visible_type_params(record, method),
                       resolver, strict=strict, finalize=finalize)
    _walk_body(module.top_level_stmts, None, resolver,
               strict=strict, finalize=finalize)


def resolve_body_refs(module: TpyModule, resolver: 'TypeResolver', *,
                      finalize: 'Callable[[TpyType], TpyType] | None',
                      stmts: 'list[TpyStmt] | None' = None) -> None:
    """The strict walk of body type references, over the bodies as the
    last eager macro left them (every definition, written or emitted,
    with its nested defs, and the module's statements) -- or over `stmts`
    alone, under the module scope. A ref that does not resolve is an
    error at its line; `finalize` applies to each type resolved here."""
    try:
        if stmts is not None:
            _walk_body(stmts, None, resolver, strict=True, finalize=finalize)
        else:
            _walk_module_bodies(module, resolver, strict=True,
                                finalize=finalize)
    except ParseError as e:
        loc = e.loc if e.loc is not None else (
            SourceLocation(e.lineno, 0) if e.lineno else None)
        raise SemanticError(e.message, loc=loc) from None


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
    if module.type_aliases and get_current_compiler() is None:
        # Alias bodies resolve in the component alias step, which needs the
        # compilation's modules (`Compiler.compile`).
        name, (_ref, loc, _tps, _kinds) = next(iter(module.type_aliases.items()))
        raise SemanticError(
            f"type alias '{name}' needs a compilation: resolve_refs outside "
            f"Compiler.compile() does not resolve type aliases", loc=loc)

    # When CPython evaluates each position at import: a base and a
    # protocol parent always, an annotation before 3.14 unless the module
    # defers them; `type` alias values, bounds and bodies never.
    annotation_kind = (EvalKind.LAZY if module.future_annotations
                       else EvalKind.ANNOTATION)

    # Resolver-bound thin wrappers so the internal callsites below stay
    # terse; the policy lives on `_resolve_value_position`.
    def _resolve(t, scope=None):
        return _resolve_value_position(resolver, t, scope)

    def _annotation(t, scope=None):
        with resolver.evaluated(annotation_kind):
            return _resolve_value_position(resolver, t, scope)

    # A bound may name a protocol (`T: Comparable`) or an enclosing/sibling
    # type param (`U: T` -- a subtype bound for representational coercion).
    # Resolve under the owner's type-param scope so the latter becomes a
    # TypeParamRef rather than failing as an unknown type.
    def _resolve_bounds(bounds, scope=None):
        if not bounds:
            return bounds
        with resolver.hole_position("a type parameter bound"):
            return {name: _resolve(t, scope) for name, t in bounds.items()}

    resolver.local_alias_names = frozenset(module.type_aliases)

    # Top-level functions (methods are resolved in the record loop
    # below; nested defs with the body walk at the end).
    for func in module.functions:
        scope = visible_type_params(func)
        with resolver.evaluated(annotation_kind):
            _resolve_signature(func, resolver, scope)
        _walk_defaults(func.defaults, scope, resolver)
        func.type_param_bounds = _resolve_bounds(func.type_param_bounds, scope)

    # All records (including nested) -- fields, methods, bases.  Record
    # methods use a merged scope (record type params + method type
    # params) when resolving param / return / vararg refs; self is also
    # resolved here so `method_expansion` sees TpyType.  Bases resolve
    # here too, so sema's own class-body validation runs after any
    # base-resolution error would surface.
    for record in module.all_records():
        scope = visible_type_params(record)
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
        _walk_defaults((f.default_expr for f in record.fields), scope, resolver)
        for method in record.methods:
            mscope = visible_type_params(record, method)
            with resolver.evaluated(annotation_kind):
                _resolve_signature(method, resolver, mscope)
            if method.self_annotation is not None:
                with resolver.hole_position(_PARAMETER):
                    method.self_annotation = _annotation(method.self_annotation, mscope)
            _walk_defaults(method.defaults, mscope, resolver)
            method.type_param_bounds = _resolve_bounds(method.type_param_bounds, mscope)

    # Protocol MethodSignatures + field types: resolve under the
    # protocol's own type-param scope.
    for protocol in module.protocols:
        scope = visible_type_params(protocol)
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
            with resolver.hole_position(_RETURN), \
                    resolver.evaluated(annotation_kind):
                msig.return_type = _resolve_return_slot(
                    resolver, msig.return_type, scope)
            _walk_defaults(msig.param_defaults, scope, resolver)
            if msig.self_annotation is not None:
                # Only a readonly, `Own` or `auto_own` one is kept, for
                # registration to refuse (`refuse_readonly_self_requirement`,
                # `refuse_writing_readonly_dunder`): the others are the
                # receiver every requirement takes.
                with resolver.hole_position(_PARAMETER):
                    resolved = _annotation(msig.self_annotation, scope)
                msig.self_annotation = (resolved if isinstance(
                    resolved, (ReadonlyType, OwnType, AutoOwnType)) else None)

    # Top-level TpyVarDecls
    for stmt in module.top_level_stmts:
        if isinstance(stmt, TpyVarDecl) and isinstance(stmt.type, _REF_TYPES):
            with resolver.evaluated(annotation_kind):
                stmt.type, stmt.written_annotation = resolver.resolve_declared(
                    stmt.type, None, class_body=False,
                    position=_decl_hole_position(stmt.init is not None))

    # Body-level type refs (in-body `TpyVarDecl.type` annotations,
    # `TpyCall.call_type`, `TpyCall.type_args`, `TpyMethodCall.type_args`)
    # resolve here where they can, so macros read resolved local types; the
    # rest wait for the strict walk on the expanded bodies.
    _walk_module_bodies(module, resolver, strict=False)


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
