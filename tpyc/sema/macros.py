"""Class-macro application phase.

Runs inside `register_record` after field-type validation and before
method expansion.  Two steps:

1. Apply pending class macros to the record.  Macros read resolved
   field types and may add methods via `ClassInfo.add_method` /
   `add_method_from_source`.
2. Resolve any `TypeRefNode`s in macro-added method bodies.  Source
   methods had their bodies resolved by the module-level
   `parse.resolve_refs.resolve_refs` walk; macro-added methods join
   the record after that walk finished and need a late cleanup pass.

Lives on the sema side (and not as a standalone compiler phase)
because the macro API (`ClassInfo`) exposes sema state -- registry
lookups for parent records, method overloads, module iteration -- that
macros like `@dataclass` and `@model` need for type-directed codegen
decisions.  This is the standard shape for type-aware-macro languages
(Zig comptime, Nim typed macros, D __traits, Scala 3 quotes all
interleave macro execution with semantic analysis).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from ..parse.nodes import (RecordLinkage, TpyCall, TpyMethodCall, note_globals,
                           visible_type_params)
from dataclasses import replace as dc_replace

from ..parse.resolve_refs import (_walk_body, promote_bare_nominals,
                                  resolve_method_body_refs)
from ..macro_api import ClassConstantView, ClassInfo, MacroError, handed
from ..macro_loader import validate_and_call_macro, call_macro_field_function
from ..diagnostics import SemanticError
from ..symbol_binding import is_macro_kind, walk_attribute_chain
from .name_alloc import install_handles


def _resolve_macro_through_attributes(
    ctx: 'SemanticContext', module_name: str, name: str,
    read_at: 'SourceLocation | None' = None,
) -> tuple[str, str] | None:
    """Walk the binding chain to find the ultimate macro source for
    `(module_name, name)`. Returns None when no hop lands on a macro
    binding -- recovers the macro registry's canonical key when the
    macro flows through re-export chains (the parser stores the
    *immediate* source on `record.pending_macros`). `read_at` places a
    decorator spelled through the module (`@m.dataclass`), which reads
    the name off it when the class is defined.
    """
    if read_at is not None:
        ctx.warn_import_time_read(None, [module_name, name], read_at)
    result = walk_attribute_chain(ctx.registry, module_name, name, is_macro_kind)
    if result is None:
        return None
    ult_mod, ult_name, _bd = result
    return (ult_mod, ult_name)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from ..parse.nodes import SourceLocation, TpyFunction, TpyRecord
    from ..typesys import FunctionInfo, TypeRegistry
    from .context import SemanticContext


def check_regular_class_method(record: 'TpyRecord',
                               method: 'TpyFunction') -> None:
    """A regular class's method has a body and no `@native("...")` name
    (an `@overload` stub excepted)."""
    # record.loc so the diagnostic points at the class header.
    if method.is_stub and not method.is_overload_stub:
        raise SemanticError(
            f"Method '{method.name}' cannot have '...' body "
            f"on a regular class (only allowed on @native classes)",
            loc=record.loc,
        )
    if method.native_name is not None:
        raise SemanticError(
            f"@native(\"...\") decorator on method '{method.name}' "
            f"is only allowed on @native classes",
            loc=record.loc,
        )


def admit_macro_methods(record: 'TpyRecord',
                        methods: 'Iterable[TpyFunction]') -> None:
    """Admit the defs a macro added to `record` (`methods`, already in
    `record.methods`). Each is the installation's own copy (`hand_over`,
    taken where the macro handed it over: `ClassInfo.add_method`,
    `emit_record`). Each is a method, whatever the macro built it as (a
    quoted nested def, `ast.function` without `is_method`), and on a
    regular class one that follows the rule a written method does."""
    for method in methods:
        method.is_method = True
        method.is_nested_def = False
        note_globals(method)
        if record.linkage == RecordLinkage.DEFAULT:
            check_regular_class_method(record, method)


def _run_class_macro(record: 'TpyRecord', cls_info: ClassInfo, macro: str,
                     run: 'Callable[[], None]') -> None:
    """Run one callback over `cls_info`, write its output back and admit the
    methods it added."""
    try:
        with handed(cls_info, macro, "class", record.name):
            run()
            cls_info.apply_to_record()
            install_handles(cls_info._ctx.name_allocator, record, record.loc)
            admit_macro_methods(record, cls_info._added_methods)
    except MacroError as e:
        raise SemanticError(str(e), e.loc or record.loc) from e


def _inherited_member_names(record: 'TpyRecord',
                            ctx: 'SemanticContext') -> set[str]:
    """The members `record`'s ancestors declare: fields, methods,
    properties and class constants."""
    out: set[str] = set()
    for base in record.bases or []:
        info = ctx.registry.get_record_for_type(base)
        if info is not None:
            out |= ctx.registry.class_member_names(info)
    return out


def run_macro_phase_for_record(
        record: 'TpyRecord', ctx: 'SemanticContext',
        class_constants: 'Sequence[ClassConstantView]' = ()) -> None:
    """Apply class macros and resolve any TypeRefNodes they left behind.
    `class_constants` are the record's class-body `Final` / `ClassVar`
    declarations, which the macros see beside its fields.

    No-op when the record carries no pending macros and contains no
    TypeRefNodes in its method bodies; safe to call unconditionally.
    """
    _apply_class_macros(record, ctx, class_constants)
    _apply_deferred_class_macros(record, ctx, class_constants)
    _resolve_macro_added_method_bodies(record, ctx)


def _apply_class_macros(record: 'TpyRecord', ctx: 'SemanticContext',
                        class_constants: 'Sequence[ClassConstantView]') -> None:
    """Apply pending class macros to a record.

    Macros may read resolved field types (set by `register_record`'s
    field validation loop before this runs) and mutate the record via
    `ClassInfo.add_method` / `add_field` / `set_match_args` / etc.
    """
    if not record.pending_macros:
        return
    registry = ctx.macro_registry
    # Reverse so innermost decorator runs first (`outer(inner(C))` semantics).
    for qname, kwargs in reversed(record.pending_macros):
        parts = qname.rsplit(".", 1)
        if len(parts) != 2:
            raise SemanticError(f"Invalid macro name '{qname}'", record.loc)
        mod_name, func_name = parts
        if ctx.macro_decorator_is_module(mod_name, func_name, record.module_macro_reads):
            raise SemanticError(f"Unknown macro '{qname}'", record.loc)
        macro_fn = registry.get_macro(mod_name, func_name) if registry else None
        if macro_fn is None:
            # Phase 6: re-export chain. The parser may have resolved
            # the decorator's source module to an intermediate that
            # itself imports the macro (e.g. `utils` re-exporting
            # `dataclass` from `dataclasses`). Walk the binding chain
            # in `ctx.module_attributes` to find the ultimate macro
            # source.
            ult = _resolve_macro_through_attributes(
                ctx, mod_name, func_name, record.module_macro_reads.get(qname))
            if ult is not None:
                ult_mod, ult_name = ult
                macro_fn = registry.get_macro(ult_mod, ult_name) if registry else None
                if macro_fn is not None:
                    qname = f"{ult_mod}.{ult_name}"
        if macro_fn is None:
            raise SemanticError(f"Unknown macro '{qname}'", record.loc)
        cls_info = ClassInfo(record, ctx, macro_origin=func_name,
                             class_constants=class_constants)
        # A generated member name hides no inherited member, whichever
        # module declares the parent.
        ctx.name_allocator.avoid(_inherited_member_names(record, ctx))

        def run() -> None:
            # Call macro-module functions in field defaults (e.g. `field()`
            # -> Field).
            for fld in cls_info.fields:
                if isinstance(fld.default_expr, (TpyCall, TpyMethodCall)):
                    result = call_macro_field_function(
                        registry, fld.default_expr, fld.loc)
                    if result is not None:
                        ctx.settle_callee(fld.default_expr, False)
                        fld.default_obj = result
            validate_and_call_macro(macro_fn, cls_info, kwargs, qname,
                                    record.loc)

        _run_class_macro(record, cls_info, func_name, run)
        record.applied_macros.append(qname)


def _apply_deferred_class_macros(
    record: 'TpyRecord', ctx: 'SemanticContext',
    class_constants: 'Sequence[ClassConstantView]',
) -> None:
    """Run callbacks registered via `ClassInfo.defer_until_macros_complete`.

    Drains the list before iterating so a deferred callback that
    re-registers (rare; would imply a self-recursive macro) raises
    rather than silently looping. Callbacks see the fully-composed
    method set produced by the eager pass.
    """
    if not record.pending_deferred_macros:
        return
    callbacks = list(record.pending_deferred_macros)
    record.pending_deferred_macros.clear()
    for origin, callback in callbacks:
        cls_info = ClassInfo(record, ctx, macro_origin=origin,
                             class_constants=class_constants)
        _run_class_macro(record, cls_info, origin or "",
                         lambda: callback(cls_info))
        if record.pending_deferred_macros:
            raise SemanticError(
                "deferred class macro registered another deferred callback "
                "(not supported)", record.loc,
            )


def _resolve_macro_added_method_bodies(record: 'TpyRecord', ctx: 'SemanticContext') -> None:
    """Resolve `TypeRefNode`s in bodies of methods added by macros.

    Macros that call `add_method_from_source(...)` produce method
    bodies with TpyTypeRef annotations (FragmentParser's walker leaves
    them unresolved).  This pass resolves them against the enclosing
    module's resolver so downstream sema sees TpyType everywhere.

    Signature-level bare `NominalType` placeholders emitted by
    `types.named(...)` are NOT promoted here -- that happens in
    `promote_macro_types` after
    `_populate_macro_deps` has made cross-module macro dependencies
    (e.g. JsonReader, JsonWriter) visible in `ctx.registry`.  Doing
    it here would only catch same-module refs and leave cross-module
    ones to the second pass anyway.

    Idempotent on source-defined methods whose bodies are already
    fully resolved.
    """
    resolver = ctx.parser_resolver
    if resolver is None:
        return
    for method in record.methods:
        resolve_method_body_refs(method, record, resolver)


def _promote_method_signature(method, registry: 'TypeRegistry') -> None:
    """Promote bare NominalType placeholders in a method's signature to
    qname-bearing form, in place."""
    method.params = [
        (name, promote_bare_nominals(t, registry)) for name, t in method.params
    ]
    if method.return_type is not None:
        method.return_type = promote_bare_nominals(method.return_type, registry)
    if method.vararg_type is not None:
        method.vararg_type = promote_bare_nominals(method.vararg_type, registry)
    if method.kwarg_type is not None:
        method.kwarg_type = promote_bare_nominals(method.kwarg_type, registry)
    if method.self_annotation is not None:
        method.self_annotation = promote_bare_nominals(method.self_annotation, registry)


def _promoted_function_info(finfo: 'FunctionInfo', registry: 'TypeRegistry') -> 'FunctionInfo':
    return dc_replace(
        finfo,
        params=[dc_replace(p, type=promote_bare_nominals(p.type, registry))
                for p in finfo.params],
        return_type=(promote_bare_nominals(finfo.return_type, registry)
                     if finfo.return_type is not None else finfo.return_type))


def promote_macro_types(ctx: 'SemanticContext', records: 'Iterable[TpyRecord]',
                        functions: 'Iterable[TpyFunction]', *,
                        function_signatures: bool) -> None:
    """Promote the bare `NominalType` placeholders macros emit
    (`types.named("Foo")`) to qname-bearing form, against `ctx.registry` as
    it stands once the macros' dependencies are in it: each record's method
    signatures and bodies, its registered fields, constructor parameters
    and method `FunctionInfo`s (captured before promotion, so overload
    resolution and the trait solve see the promoted types); each function's
    body (nested-def signatures included) and, with `function_signatures`
    (a builder's emitted functions), its signature and `FunctionInfo`."""
    resolver = ctx.parser_resolver
    if resolver is None:
        return
    registry = ctx.registry
    for record in records:
        for method in record.methods:
            _promote_method_signature(method, registry)
            scope = visible_type_params(record, method)
            _walk_body(method.body, scope, resolver, promote_registry=registry)
        info = registry.get_record(record.name)
        if info is None:
            continue
        for f in info.fields:
            f.type = promote_bare_nominals(f.type, registry)
        info.init_params = [(n, promote_bare_nominals(t, registry), d)
                            for n, t, d in info.init_params]
        for overloads in info.methods.values():
            for i, finfo in enumerate(overloads):
                overloads[i] = _promoted_function_info(finfo, registry)
    for func in functions:
        if function_signatures:
            _promote_method_signature(func, registry)
            # In place: the function's body analysis finds this very object.
            for finfo in registry.get_function(func.name) or ():
                for p in finfo.params:
                    p.type = promote_bare_nominals(p.type, registry)
                if finfo.return_type is not None:
                    finfo.return_type = promote_bare_nominals(finfo.return_type, registry)
        _walk_body(func.body, visible_type_params(func), resolver,
                   promote_registry=registry)
