"""Semantic storage facts recorded alongside the selected lowering operation."""

from dataclasses import replace
from typing import TYPE_CHECKING

from ...symbol_binding import SymbolKind
from ...type_def_registry import zero_value_of

from ...parse.nodes import TpyFieldAccess, TpyName, TpySubscript, TupleElemCapture
from ...typesys import pointer_repr_optional, union_borrow_form
from ...typesys import (
    NominalType, OptionalType, ReadonlyType, TupleType, TpyType,
    UnionType, is_void_like_type, unwrap_own, unwrap_readonly,
    unwrap_ref_type,
)
from ..scalar_leaves import (holds_elements, native_container_type, leaf_constant, leaf_global, modeled_hierarchy, record_owner, storage_leaf,
                             view_leaf)
from ..nodes import (
    Form, THIRAliasBinding, THIRBorrowedRecord, THIRExpr, THIRFieldAccess, THIRFieldIdentity, THIRName,
    THIROptionalLayout, THIRRecordLayout, THIRSubscript, THIRTupleLayout, THIRUnionLayout,
    THIRCoerce, THIRLiteral, UNION_MEMBER_COERCION, THIRSelf, THIRUnionLiteral, THIRGlobalBinding, THIRHoistedBinding,
    THIRWrapperDefault, THIROwnedRecord,
    THIRCall, THIRCtorCall, THIRMethodCall, record_rvalue_storage,
)

if TYPE_CHECKING:
    from ...sema.analyzer import SemanticAnalyzer
    from .context import _LowerCtx


def global_name_binding(name: str, typ: TpyType, lc: '_LowerCtx') -> THIRGlobalBinding | None:
    analyzer = lc.analyzer
    if (not lc.global_binding_scope or lc.top_level_scope or lc.in_nested_def or name in lc.prescan.param_names
            or not leaf_global(typ) or not lc.prescan.binds_global(name)
            or name not in analyzer.ctx.top_level_decls or name in lc.prescan.native_globals):
        return None
    declared = analyzer.ctx.global_scope.lookup(name)
    if declared is None:
        binding = analyzer.global_ns.lookup_local(name)
        declared = binding.type if binding is not None else None
    if declared != typ:
        return None
    return THIRGlobalBinding(analyzer.ctx.cpp_module_name, name, typ,
                             name in lc.prescan.global_seeded)


def module_global_binding(module: str, name: str, typ: TpyType,
                          analyzer: 'SemanticAnalyzer') -> THIRGlobalBinding | None:
    info = analyzer.registry.get_module(module)
    if not leaf_global(typ) or info is None or info.module_attributes is None:
        return None
    cell = info.module_attributes.get(name)
    variable = info.variables.get(name)
    if (cell is None or cell.binding.kind is not SymbolKind.VARIABLE
            or cell.binding.defining_module is not None or variable is None
            or variable.native_cpp_name is not None or variable.is_pointer or variable.type != typ):
        return None
    # Reexports do not preserve Python's imported binding snapshot.
    return THIRGlobalBinding(module, cell.binding.canonical_name, typ)


def record_receiver(typ: TpyType, readonly: bool,
                    analyzer: 'SemanticAnalyzer') -> THIRBorrowedRecord | None:
    """The borrow of a named record (not a protocol) a value of `typ` read
    at `readonly` access is: a resumable frame's receiver, which spells its
    `__self` field from it for every record a method frame can be on, a
    generic one and one whose hierarchy MIR does not model included."""
    typ = unwrap_readonly(unwrap_ref_type(typ))
    if not isinstance(typ, NominalType) or typ.is_protocol:
        return None
    if analyzer.registry.get_record_for_type(typ) is None:
        return None
    return THIRBorrowedRecord(typ, readonly)


def borrowed_record(typ: TpyType, readonly: bool,
                    analyzer: 'SemanticAnalyzer') -> THIRBorrowedRecord | None:
    """The borrow of a record MIR models, for a value of `typ` read at
    `readonly` access: a `record_receiver` that is not generic and whose
    hierarchy MIR models."""
    bare = unwrap_readonly(unwrap_ref_type(typ))
    if isinstance(bare, NominalType) and bare.type_args:
        return None
    reference = record_receiver(typ, readonly, analyzer)
    if (reference is None or modeled_hierarchy(
            analyzer.registry.get_record_for_type(reference.type)) is None):
        return None
    return reference


def hoisted_binding(name: str, typ: TpyType, analyzer: 'SemanticAnalyzer', *,
                    borrow: bool = False, readonly: bool = False) -> THIRHoistedBinding | None:
    if (storage_leaf(typ) or view_leaf(typ)) and not borrow:
        return THIRHoistedBinding(name, typ)
    if isinstance(typ, TupleType):
        layout = tuple_layout(typ, analyzer, borrow=borrow, readonly=readonly)
        return THIRHoistedBinding(name, typ, tuple_layout=layout) if layout is not None else None
    if not borrow:
        if isinstance(typ, OptionalType):
            layout = optional_layout(typ, analyzer, borrow=False, readonly=readonly)
            if layout is not None:
                return THIRHoistedBinding(name, typ, optional_layout=layout,
                                         physical_default=THIRWrapperDefault(0, None))
        if isinstance(typ, UnionType):
            layout = union_layout(typ, analyzer, borrow=False, readonly=readonly)
            if layout is not None:
                first = layout.elements[0]
                default = None if first is None else zero_value_of(first)
                # A first member with no declared zero (an enum) has no
                # physical default to publish, so the hoist stays unmodeled.
                if first is not None and default is None:
                    return None
                return THIRHoistedBinding(name, typ, union_layout=layout,
                                         physical_default=THIRWrapperDefault(0, default))
        return None
    if pointer_repr_optional(typ) is not None:
        layout = optional_layout(typ, analyzer, borrow=True, readonly=readonly)
        return THIRHoistedBinding(name, typ, optional_layout=layout) if layout is not None else None
    reference = borrowed_record(typ, readonly, analyzer)
    return THIRHoistedBinding(name, typ, borrowed_record=reference) if reference is not None else None


def alias_binding(source: THIRExpr, typ: TpyType, readonly: bool,
                  analyzer: 'SemanticAnalyzer') -> THIRAliasBinding | None:
    if not isinstance(source, (THIRName, THIRSelf)):
        return None
    reference = borrowed_record(typ, readonly, analyzer)
    if reference is None:
        return None
    if unwrap_readonly(unwrap_ref_type(source.result_type)) != reference.type:
        return None
    return THIRAliasBinding(source.name if isinstance(source, THIRName) else "self", reference)


def record_chain(info, registry) -> tuple:
    """A record and its ancestors: a subclass's implicit special members run
    its bases' custom ones, so a special-member fact holds for the chain."""
    return (info, *registry.iter_field_ancestors(info))


def record_copy_hook(t: 'TpyType | None', analyzer) -> 'bool | None':
    """Whether a copy of record type `t` runs a user `__copy__`: its class
    chain defines one, or a field's copy does (`_copy_runs_hook`) -- an
    implicit copy constructor copies every field. None where `t` names no
    known record. The chain itself, not `record_layout` (which leaves out
    generic records)."""
    if t is None:
        return None
    core = unwrap_readonly(unwrap_ref_type(unwrap_own(t)))
    if analyzer.registry.get_record_for_type(core) is None:
        return None
    return _copy_runs_hook(core, analyzer, set())


def copy_runs_hook(t: TpyType, analyzer) -> bool:
    """Whether copying a value of any type `t` runs a user `__copy__`
    (`record_copy_hook` at a record)."""
    return _copy_runs_hook(t, analyzer, set())


def _copy_runs_hook(t: TpyType, analyzer, seen: set) -> bool:
    """Whether copying a value of type `t` runs a user `__copy__`: a record
    whose chain defines one or one of whose fields' copies does, a tuple,
    Optional or union member, a native container's element. A handle (a
    `Ptr`, a view) copies no referent."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_own(t)))
    if isinstance(t, (TupleType, UnionType)):
        return any(_copy_runs_hook(m, analyzer, seen)
                   for m in t.inner_types())
    if isinstance(t, OptionalType):
        return _copy_runs_hook(t.inner, analyzer, seen)
    if native_container_type(t):
        return any(_copy_runs_hook(a, analyzer, seen)
                   for a in t.type_args if isinstance(a, TpyType))
    registry = analyzer.registry
    info = registry.get_record_for_type(t)
    if info is None or t in seen:
        return False
    seen.add(t)
    if any(r.has_copy for r in record_chain(info, registry)):
        return True
    return any(
        _copy_runs_hook(analyzer.type_ops.field_type_of(f.type, t, r),
                        analyzer, seen)
        for r, f in registry.construction_order_fields(info))


def record_layout(typ: TpyType, analyzer: 'SemanticAnalyzer') -> THIRRecordLayout | None:
    reference = borrowed_record(typ, False, analyzer)
    if reference is None:
        return None
    registry = analyzer.registry
    info = registry.get_record_for_type(reference.type)
    chain = record_chain(info, registry)
    ancestors = chain[1:]
    # Every field is keyed by its declaring owner, in the one identity spelling.
    fields = tuple(THIRFieldIdentity(record_owner(r), f.name, f.type)
                   for r, f in registry.construction_order_fields(info))
    return THIRRecordLayout(
        reference.type, fields,
        info.has_init and len(info.get_method_overloads("__init__")) == 1,
        any(r.has_copy for r in chain), any(r.has_move for r in chain), any(r.has_del for r in chain),
        all(not r.is_nocopy for r in chain), all(r.is_movable and r.move_override is not False for r in chain),
        tuple(record_owner(r) for r in ancestors),
    )


def storage_borrow(source: THIRExpr, typ: TpyType, readonly: bool,
                   analyzer: 'SemanticAnalyzer') -> THIRBorrowedRecord | None:
    match source:
        case THIRFieldAccess() if source.field_identity is not None and source.form is Form.STORAGE:
            selected = source.field_identity.type
        case THIRSubscript() if source.deref and source.tuple_index is not None and source.form is Form.BORROW:
            tuple_type = unwrap_readonly(unwrap_ref_type(source.receiver.result_type))
            if (not isinstance(source.receiver, THIRName) or not isinstance(tuple_type, TupleType)
                    or not 0 <= source.tuple_index < len(tuple_type.element_types)):
                return None
            selected = tuple_type.element_types[source.tuple_index]
        case _:
            return None
    reference = borrowed_record(typ, readonly, analyzer)
    if (reference is None or unwrap_readonly(unwrap_ref_type(selected)) != reference.type
            or unwrap_readonly(unwrap_ref_type(source.result_type)) != reference.type):
        return None
    return reference


def tuple_layout(typ: TpyType, analyzer: 'SemanticAnalyzer', *,
                 captures: tuple[TupleElemCapture, ...] | None = None,
                 borrow: bool = False, readonly: bool = False,
                 own_records: bool = False) -> THIRTupleLayout | None:
    """Describe only selected flat payloads, never infer ownership from a tuple type."""
    if not isinstance(typ, TupleType):
        return None
    if captures is not None and len(captures) != len(typ.element_types):
        return None
    elements: list[TpyType | THIRBorrowedRecord | THIROwnedRecord] = []
    for i, element in enumerate(typ.element_types):
        mode = captures[i] if captures is not None else (
            TupleElemCapture.REF if borrow else TupleElemCapture.VALUE)
        if storage_leaf(element):
            if captures is not None and mode is not TupleElemCapture.VALUE:
                return None
            elements.append(element)
        else:
            if own_records and captures is not None and mode is TupleElemCapture.VALUE:
                reference = borrowed_record(element, readonly, analyzer)
                if reference is None:
                    return None
                elements.append(THIROwnedRecord(reference.type, reference.readonly))
                continue
            if mode not in (TupleElemCapture.REF, TupleElemCapture.CONST_REF):
                return None
            reference = borrowed_record(
                element, readonly or mode is TupleElemCapture.CONST_REF
                or isinstance(element, ReadonlyType), analyzer)
            if reference is None:
                return None
            elements.append(reference)
    return THIRTupleLayout(tuple(elements))


def tuple_parameter_layout(typ: TpyType, analyzer: 'SemanticAnalyzer', *,
                           readonly: bool) -> THIRTupleLayout | None:
    # Ref describes parameter passing; Own must survive normalization and fail eligibility.
    typ = unwrap_ref_type(typ)
    readonly = readonly or isinstance(typ, ReadonlyType)
    typ = unwrap_ref_type(unwrap_readonly(typ))
    return tuple_layout(typ, analyzer, borrow=True, readonly=readonly)


def optional_layout(typ: TpyType, analyzer: 'SemanticAnalyzer', *,
                    borrow: bool, readonly: bool = False) -> THIROptionalLayout | None:
    outer_readonly = isinstance(unwrap_ref_type(typ), ReadonlyType)
    typ = unwrap_readonly(unwrap_ref_type(typ))
    if not isinstance(typ, OptionalType):
        return None
    inner = unwrap_readonly(typ.inner)
    if storage_leaf(inner):
        return THIROptionalLayout(inner) if not typ.uses_pointer_repr() else None
    if not borrow:
        return None
    reference = borrowed_record(typ.inner, readonly or outer_readonly
                                or isinstance(typ.inner, ReadonlyType), analyzer)
    return THIROptionalLayout(reference) if reference is not None else None


def union_layout(typ: TpyType, analyzer: 'SemanticAnalyzer', *,
                 borrow: bool, readonly: bool = False) -> THIRUnionLayout | None:
    outer_readonly = isinstance(unwrap_ref_type(typ), ReadonlyType)
    typ = unwrap_readonly(unwrap_ref_type(typ))
    if not isinstance(typ, UnionType) or typ.needs_wrapper():
        return None
    if len({unwrap_readonly(m) for m in typ.members}) != len(typ.members):
        return None
    # A borrow holder of a union with no borrow form holds it by value,
    # which this layout does not describe.
    if borrow and union_borrow_form(typ) is None:
        return None
    elements: list[TpyType | THIRBorrowedRecord | None] = []
    for member in typ.members:
        if is_void_like_type(member):
            elements.append(None)
        elif typ.member_is_pointer(borrow, member):
            if (outer_readonly or isinstance(member, ReadonlyType)) and not readonly:
                return None
            reference = borrowed_record(member, readonly, analyzer)
            if reference is None:
                return None
            elements.append(reference)
        elif storage_leaf(member):
            elements.append(member)
        else:
            return None
    return THIRUnionLayout(typ, tuple(elements), borrow)


def union_literal(expr: THIRExpr | None, layout: THIRUnionLayout) -> THIRUnionLiteral | None:
    """The alternative a literal value engages: the member its conversion
    carries (sema's landing), the absence for `None`."""
    member = None
    while isinstance(expr, THIRCoerce):
        if (expr.coercion_name not in ("int_literal_to_fixed_int",
                                       UNION_MEMBER_COERCION)
                or expr.wrap is not None):
            return None
        member = expr.member if expr.member is not None else member
        expr = expr.expr
    if not isinstance(expr, THIRLiteral):
        return None
    if expr.value is None:
        return THIRUnionLiteral(layout, layout.elements.index(None), None) if None in layout.elements else None
    # A literal lowered as its member's own render names it by its type.
    if member is None and expr.result_type in layout.elements:
        member = expr.result_type
    if member in layout.elements and leaf_constant(member, expr.value):
        return THIRUnionLiteral(layout, layout.elements.index(member), expr.value)
    return None


def full_expression_record(expr: THIRExpr, analyzer: 'SemanticAnalyzer') -> THIRExpr:
    """Grant a record rvalue -- a construct, or a TPy callee's `Own[R]`
    result (fresh storage, as a construct is; a bare record result is a
    borrow) -- storage of its full expression, under one eligibility."""
    call = (isinstance(expr, (THIRCall, THIRMethodCall)) and expr.resolved_callee is not None
            and expr.resolved_callee.signature.hands_over(expr.result_type))
    if not (isinstance(expr, THIRCtorCall) and not expr.brace_init or call):
        return expr
    if expr.form is not Form.STORAGE:
        return expr
    layout = record_layout(expr.result_type, analyzer)
    if (layout is None or layout.type != expr.result_type or not layout.unique_constructor
            or layout.custom_copy or layout.custom_move or layout.custom_destructor
            or any(not storage_leaf(f.type) for f in layout.fields)):
        return expr
    return replace(expr, full_expression_storage=THIROwnedRecord(layout.type))


def direct_field(expr: TpyFieldAccess,
                 analyzer: 'SemanticAnalyzer',
                 receiver: THIRExpr | None = None) -> THIRFieldIdentity | None:
    tuple_receiver = (isinstance(expr.obj, TpySubscript)
                      and isinstance(receiver, THIRSubscript)
                      and receiver.tuple_index is not None)
    field_receiver = (isinstance(expr.obj, TpyFieldAccess)
                      and isinstance(receiver, THIRFieldAccess)
                      and receiver.field_identity is not None)
    temporary_receiver = receiver is not None and record_rvalue_storage(receiver) is not None
    element_receiver = (isinstance(expr.obj, TpySubscript) and isinstance(receiver, THIRSubscript)
                        and receiver.tuple_index is None and holds_elements(receiver.receiver.result_type))
    if ((not isinstance(expr.obj, TpyName) and not tuple_receiver and not field_receiver and not temporary_receiver
         and not element_receiver)
            or expr.hidden_call is not None
            or expr.deref_depth or expr.needs_optional_runtime_check
            or expr.unbound_self_parent_type is not None
            or expr.class_constant_owner is not None
            or expr.native_field_name is not None):
        return None
    typ = analyzer.get_expr_type(expr.obj)
    reference = borrowed_record(typ, False, analyzer) if typ is not None else None
    if reference is None:
        return None
    return field_identity(reference.type, expr.field, analyzer)


def field_identity(receiver: NominalType, name: str, analyzer: 'SemanticAnalyzer', *,
                   start: NominalType | None = None) -> THIRFieldIdentity | None:
    """The identity of field `name` read through a `receiver` record: keyed
    by the record that declares it (`TypeRegistry.declaring_record`), seen
    from `start` (an explicit `Start.name`, `start` a struct-base ancestor of
    `receiver`) or from `receiver` itself, for every declared member: which
    shapes a consumer models is that consumer's question."""
    registry = analyzer.registry
    info = registry.get_record_for_type(receiver)
    start_info = registry.get_record_for_type(start) if start is not None else None
    if info is None or start is not None and start_info is None:
        return None
    found = registry.declaring_record(info, name, start=start_info)
    if found is None:
        return None
    declaring, member = found
    return THIRFieldIdentity(record_owner(declaring), member.name, member.type)
