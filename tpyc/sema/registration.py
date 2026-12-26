"""
TurboPython Type Registration

Registers builtin types, records, protocols, and functions.
"""

from __future__ import annotations
import os
from contextlib import contextmanager
from enum import Enum, auto
from functools import partial
from dataclasses import dataclass, field, replace as dc_replace, fields as _dc_fields
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING


def _adopt_skeleton(skeleton, full):
    """Copy every dataclass field of `full` onto `skeleton` in place
    and return the skeleton. Peers' analyzer registries capture a
    reference to the skeleton during `bind_imports`; mutating its
    fields in place propagates freshly-finalized data without
    orphaning peer references. The name-equality check guards
    against a future `register_*` site picking up the wrong
    skeleton.
    """
    assert skeleton.name == full.name, (
        f"skeleton/full name mismatch: {skeleton.name!r} vs {full.name!r}"
    )
    for fld in _dc_fields(skeleton.__class__):
        setattr(skeleton, fld.name, getattr(full, fld.name))
    return skeleton

from .may_interrupt import warn_dead_interrupt_handlers
from .overloads import OverloadAmbiguityError, call_ranking, operand_param_type
from .arg_binding import callable_with_no_argument
from ..modules.defs import COMPARISON_DUNDERS
from .record_traits import derive_record_traits
from ..facts import FactInvariantError, Seal, at_seal, is_published, provides, seal_instance
from ..emitted_members import clone_families
from ..typesys import (ElementEffect, is_any_int_type, is_numeric_type, unwrap_own,
    param_takes_ownership, without_value_own, ReadonlyType, AutoOwnType,
    readonly_reason, param_readonly_as_declared, param_access_core, declared_param,
    ReadonlyCause, READONLY_RESULT_CAUSE_RANK, strongest_readonly_cause, readonly_result, readonly_protects, RESULT_ROOT,
    mark_overload_group, name_overload_variants,
    unique_cpp_name,
    TpyType, NominalType, TypeParamRef, SelfType, RecordInfo, InitInheritBlock, InitInheritBlocker, FieldInfo, FunctionInfo, FunctionLinkage, PropertyInfo, is_fn_type, contains_fn_type,
    TypeParamKind, OwnType, VoidType, admits_generator_return, iterator_return_needs_no_yield, ParamInfo, MethodSignature, ProtocolInfo, is_protocol_type, AnyType, PtrType, RefType,
    InteriorMutableType, IntLiteralType,
    BaseInitDuty, CppDefaultInit, cpp_default_init, cpp_default_init_blocker,
    init_is_default_ctor,
    is_c_abi_allowed, c_abi_type_hint, C_ABI_TYPE_ERROR,
    type_contains_own,
    IMPLICIT_READONLY_METHODS, CONST_PARAMS_METHODS, FinalType, make_span, make_varargs,
    try_unwrap_class_constant, contains_hole, is_final_allowed_inner,
    FINAL_INNER_TYPE_ERROR, is_classvar_allowed_inner, CLASSVAR_INNER_TYPE_ERROR,
    hole_needs_value_message,
    is_void_like_type,
    STRVIEW, INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64, BIGINT, BOOL, NONE, VOID, TupleType, final_type_str_to_strview,
    make_awaitable,
    make_cancellable,
    register_return_exception, is_return_exception,
    attach_type_param_bounds, without_type_param_bounds, is_value_type_bound,
    has_auto_readonly, has_auto_own,
    qualify_exception_name, implicit_error_return, async_error_return_refusal,
    ensure_qualified,
    OptionalType, UnionType, LiteralType, NoneType,
    C3LinearizationError,
    same_base_type,
    bare_name,
    contains_type_param,
    contains_type_kind_param,
    unwrap_readonly,
    unwrap_ref_type,
    unwrap_send_sync,
    CallSpellingKind, call_spelling, has_body, is_binding, emits_cpp_defaults, is_owned_leaf,
    access_free, declared_result_readonly, strip_auto_readonly,
    twin_takes_variant_args, without_readonly,
)
from ..compilation_context import get_current_compiler, require_current_compiler
from ..module_names import public_module_name
from ..parse import (
    TpyRecord, TpyProtocol, TpyEnum, TpyFunction, TpyExpr, TpyStmt, TpyVarDecl, RecordLinkage,
    TpyFieldAccess, TpyName, TpyBinOp, TpyReturn, TpyMethodCall, TpyCall, TpyExprStmt,
    TpyNoneLiteral, TpyStrLiteral, TpyRaise, TpyTry, collect_name_refs,
    TpyForEach, TpyNestedDef, TpyWith, TpyUnaryOp,
)
from .call_lends import NO_CALLS, lends_by_signature, stub_result_lenders
from .storage_walk import holder_root
from ..parse.nodes import (COPY_HOOK, INIT_METHOD, DefaultCallee,
                          DefaultReferent, binds_in_class_body,
                          home_of, is_bound_callee, walk_expr_tree,
                          OverloadForm, SourceLocation,
                          is_base_init_call, walk_body_stmts, written_names)
from ..identity_map import IdentityMap, IdentitySet
from ..parse.parser import auto_declare_fields_from_init, order_fields_by_init
from ..run_bindings import RunBindingKind, pair_overload_stubs
from ..namespace import (BindingKind, BodyBinding, ConstantDecl, NameBinding,
                         Namespace, body_binding_note)
from .send_chain import why_not_send, why_not_sync, render_chain
from ..type_def_registry import (
    _boundary_inner, boundary_optional_inner,
    is_fixed_int_type, int_traits_of,
    attach_dynamic_type_def, TypeCategory, EnumInfo, enum_info_of, type_def_of,
    get_type_def, NativeMembers, latch_native_members, TypeDef, ParamPassing,
    factory_qnames_in_module, protocol_info_of, return_exception_marker,
    protocol_registered, protocol_ancestors,
    is_str_type, is_borrowing_view_type, is_bool_type, is_int_enum_type,
)
from ..diagnostics import SemanticError
from .method_expansion import (copy_overload_implementation,
                               expand_methods_for_record)
from .type_ops import (VALUE_TYPE_PROTOCOL, BoundScope,
                       int_type_param_as_type_error)
from ..value_category import (frame_param_lends, is_iterator_protocol,
                              iterator_source_callee, param_type_can_lend,
                              peel_coerce)
from .macros import promote_macro_types, run_macro_phase_for_record
from .operators import DUNDER_CPP_TEMPLATES, OPERATOR_DUNDERS
from ..macro_api import ClassConstantView
from .literal_utils import (NO_VALUE, const_expr_type, constant_value,
                            is_number, is_number_slot, lands_in,
                            literal_member, enriched_literal,
                            ranks_literals)
from .default_judge import (generic_slot, non_constant_default_message,
                            per_call_refusal, prefilter)
from ..typesys import (DefaultDecl, JudgedDefault, default_read,
                      delegating_default_ctor, judged_of, own_default)
from ..typesys import make_ref, RefType, body_function_info, body_method_info
from ..symbol_binding import (
    SymbolBinding, SymbolKind, install_binding, lookup_imported,
    protocol_kind_for, resolve_type_path,
)
from ..parse.nodes import body_contains_yield, fresh_def, name_path

from .context import ConstantReads, type_param_here, type_param_kind

if TYPE_CHECKING:
    from .context import SemanticContext
    from .default_judge import DefaultJudge
    from .type_ops import TypeOperations
    from .protocols import ProtocolChecker
    from .compatibility import TypeCompatibility
    from ..typesys import TypeRegistry

from tpyc import modules as builtin_modules
from .. import qnames

INT_ENUM_UNDERLYING_MAP: dict[str, TpyType] = {
    "int": INT32,
    "int8": INT8, "int16": INT16, "int32": INT32, "int64": INT64,
    "uint8": UINT8, "uint16": UINT16, "uint32": UINT32, "uint64": UINT64,
}


def ref_normalize(fi: FunctionInfo) -> None:
    """Wrap `fi`'s non-value parameter and return types in RefType, once:
    the reference form every registered function's signature takes."""
    if isinstance(fi.return_type, RefType):
        return
    fi.return_type = make_ref(fi.return_type)
    fi.params = [dc_replace(p, type=make_ref(p.type)) if isinstance(p, ParamInfo)
                 else (p[0], make_ref(p[1])) for p in fi.params]


def enum_qname(module_name: str | None, cpp_namespace: str | None, name: str) -> str:
    """The TypeDef qname of an enum. `module_name` None is the entry module
    (EnumInfo.module_name stays None there, so codegen emits no namespace
    prefix), whose qname prefix is `__main__`."""
    raw = module_name if module_name is not None else "__main__"
    return f"{public_module_name(raw, cpp_namespace)}.{name}"


def enum_info_of_ast(enum: TpyEnum, module_name: str | None) -> EnumInfo:
    """The facts of an enum, all known from its parse. The skeleton minted
    for a cycle peer and `register_enum` attach the same facts, so a peer's
    registration-time reads (field defaults, value-type fields, class macros)
    see the members before the defining module registers. Validation stays
    in `register_enum`: an unknown underlying type falls back to INT32 here."""
    underlying = INT32
    if enum.is_int_enum and enum.underlying_type_name:
        underlying = INT_ENUM_UNDERLYING_MAP.get(enum.underlying_type_name, INT32)
    # @native: normalize native_name to canonical global-scope form
    # (always ::-prefixed). Bare @native -> "::<short>"; explicit
    # @native("ns::E") -> "::ns::E"; already-prefixed left alone.
    native_name: str | None = None
    if enum.is_native:
        raw = enum.native_name or enum.name
        native_name = raw if raw.startswith("::") else f"::{raw}"
    return EnumInfo(
        members=tuple(m for m, _, _ in enum.members),
        member_values=tuple((m, v) for m, v, _ in enum.members),
        underlying_type=underlying,
        is_int_enum=enum.is_int_enum,
        module_name=module_name,
        str_is_value=enum.str_is_value,
        is_native=enum.is_native,
        native_name=native_name,
        cpp_member_names=tuple(enum.cpp_member_names.items()),
        has_explicit_values=enum.has_explicit_values,
    )


def attach_enum_type_def(qname: str, info: EnumInfo) -> TypeDef:
    """Attach (or re-attach) an enum's facts."""
    return attach_dynamic_type_def(qname, TypeCategory.ENUM, enum=info, is_value_type=True)


def _vararg_span_type(elem_type: 'TpyType') -> NominalType:
    """Build the sema-level body-view type for a *args parameter.

    Preserves the user's mutability intent in the element type: `*xs: T`
    lowers to varargs[T] (mutable vararg, codegen `varargs<T>`), `*xs: readonly[T]`
    to varargs[readonly[T]] (readonly vararg, codegen `varargs<const T>`). The
    element const-ness is the single source of truth for body mutability and
    for whether a readonly source may be unpacked into the slot. The varargs
    type is distinct from Span so a vararg is not accepted where a Span[T] is
    expected (no std::span conversion exists).
    """
    return make_varargs(elem_type)


_NO_ELEMENT_MEMBER = ("requires a @readonly __iter__ returning Iterator[T] for "
                      "one of the class's own type parameters: the element the "
                      "type owns")


def _declared_native_members(record: RecordInfo) -> NativeMembers | str | None:
    """The storage members a native record's stub declares: the type
    parameter its readonly `__iter__` yields (two for a tuple of
    parameters, which no cursor binds), and the parameter its `__getitem__`
    returns when that is another one. None when the stub declares no
    element, a string when its declarations disagree."""
    params = record.type_params

    def position(typ: object) -> int | None:
        typ = unwrap_readonly(typ) if isinstance(typ, TpyType) else typ
        return params.index(typ.name) if isinstance(typ, TypeParamRef) and typ.name in params else None

    yields: set[tuple[int, ...]] = set()
    for method in record.get_method_overloads("__iter__"):
        iterator = method.return_type
        if (not method.declared_readonly or not isinstance(iterator, NominalType)
                or iterator.qualified_name() != qnames.ITERATOR or len(iterator.type_args) != 1):
            continue
        yielded = iterator.type_args[0]
        parts = yielded.element_types if isinstance(yielded, TupleType) else (yielded,)
        positions = tuple(position(p) for p in parts)
        if None not in positions and len(set(positions)) == len(positions) and len(positions) in (1, 2):
            yields.add(positions)
    if not yields:
        return None
    if len(yields) != 1:
        return "declares more than one element: its readonly __iter__ overloads yield different type parameters"
    yielded_positions, = yields
    subscripts = {(result, position(method.params[0].type))
                  for method in record.get_method_overloads("__getitem__")
                  if len(method.params) == 1 and (result := position(method.return_type)) is not None}
    if len(yielded_positions) == 2:
        if subscripts:
            return "iterates two members at once and also declares a subscript member"
        return NativeMembers(yielded_positions[0], yielded_positions[1], keyed=False, cursor=False)
    element, = yielded_positions
    if not subscripts:
        return NativeMembers(element, None, keyed=False, cursor=True)
    if len(subscripts) != 1:
        return "declares more than one subscript member: its __getitem__ overloads return different type parameters"
    (result, key), = subscripts
    if key is not None and key != element:
        return "declares a subscript keyed by a type parameter its __iter__ does not yield"
    if result != element and key is None:
        return "declares a subscript returning a member other than its element, which must be keyed by the element"
    return NativeMembers(element, None if result == element else result, keyed=key is not None, cursor=True)


def _is_valid_type_param_bound(t: 'TpyType') -> bool:
    """A bound usable on a type parameter: a protocol (capability or
    @dynamic), a sibling/enclosing type param (`U: T`), or a class
    (`U: Animal`, `U: dict[str, int32]`). The latter two are subtype
    bounds for representational coercion; the C++-upcast soundness they
    promise is enforced at instantiation, not at registration."""
    if is_protocol_type(t):
        return True
    if isinstance(t, TypeParamRef):
        return True
    if not (isinstance(t, NominalType) and t.is_record):
        return False
    td = type_def_of(t)
    return td is not None and td.record is not None


_LINKAGE_MAP = {
    'DEFAULT': FunctionLinkage.DEFAULT,
    'NATIVE': FunctionLinkage.NATIVE,
    'NATIVE_C': FunctionLinkage.NATIVE_C,
    'EXPORT_C': FunctionLinkage.EXPORT_C,
}


def _emits_own_variant(variant: TpyFunction) -> bool:
    """Whether one member of an overload set is emitted as a C++ function
    of its own (a bodied `@dispatch` variant), so it can take its own name.
    A `@native` / `@cpp_template` member keeps its runtime symbol: C++
    chooses among the hand-written runtime overloads."""
    return (not is_binding(variant) and not variant.is_export
            and variant.builtin_function_key is None)


def _clone_families(infos: list[FunctionInfo]) -> list[list[FunctionInfo]]:
    """`clone_families` of one method set's registered variants."""
    return clone_families(infos, lambda fi: tuple(
        (without_readonly(p.type), p.keyword_only) for p in fi.params))


def _cpp_param_key(t: TpyType) -> object:
    """A parameter type as its C++ parameter form where two TPy value types
    share one (`str` / `StrView` -> `std::string_view`); any other type
    as itself."""
    if (isinstance(t, NominalType) and not t.type_args
            and t.is_value_type()):
        return ("cpp", t.to_cpp_param_type())
    return t


def _own_member_names(ri: RecordInfo) -> dict[str, SourceLocation | None]:
    """The C++ member names `ri`'s own struct declares from its source --
    its methods, fields, class constants, properties and their
    `set_<prop>` setters -- each with the declaration it comes from."""
    names: dict[str, SourceLocation | None] = {}
    for name, infos in ri.methods.items():
        decl = next((fi.variant_decl for fi in infos
                     if fi.variant_decl is not None), None)
        names.setdefault(name, decl.loc if decl is not None else None)
    for fld in (*ri.fields, *ri.class_constants.values()):
        names.setdefault(fld.name, fld.loc)
    for prop, info in ri.properties.items():
        for accessor, member in ((info.getter, prop),
                                 (info.setter, f"set_{prop}")):
            if accessor is None:
                continue
            decl = accessor.variant_decl
            names.setdefault(member, decl.loc if decl is not None else None)
    return names


def _member_call_template(variant: str, fi: FunctionInfo) -> str:
    """The operator spelling of a named dunder variant: its member call."""
    args = ", ".join(f"{{{i}}}" for i, p in enumerate(fi.params)
                     if not p.is_variadic)
    return f"({{self}}).{variant}({args})"


def refuse_writing_readonly_dunder(name: str, params: 'list[ParamInfo]',
                                   writes: bool, registry,
                                   loc: 'SourceLocation | None', *,
                                   consumes: bool = False) -> None:
    """The dunders that are always readonly, refused at the declaration
    when they write or consume an operand (`consumes`: the receiver is
    `Own[Self]`).

    A truth dunder the truth test can call (a call with no argument
    binds) may not write its object: every truth test reads the value, so
    a writing one would run only where the value happens to be writable --
    a consuming `self: Own[Self]` one included.

    A comparison dunder is readonly as a whole, receiver and argument: the
    runtime compares readonly operands (a union, `min` / `max`, a
    container's `==`), so one that writes or consumes either -- an `Own`
    argument moved in included -- would answer only where both operands
    happen to be writable."""
    if (name in ("__bool__", "__len__") and writes
            and callable_with_no_argument(params, registry)):
        raise SemanticError(
            f"{name} must not modify the object: __bool__ and __len__ are "
            f"always readonly; move the state change into a named method",
            loc)
    if name in COMPARISON_DUNDERS and (
            writes or consumes or any(_consumes_argument(p) for p in params)):
        raise SemanticError(
            f"{name} must not modify its operands: comparison methods "
            f"(__eq__, __ne__, __lt__, __le__, __gt__, __ge__) are always "
            f"readonly; move the state change into a named method", loc)


def _consumes_argument(param: ParamInfo) -> bool:
    """A parameter that moves its argument in (a `*args` pack each of its
    elements); an `Own` of a value type, at any depth, transfers nothing
    the caller could observe."""
    return param_takes_ownership(without_value_own(
        operand_param_type(param, keep_readonly=True)))


def _contains_self_type(typ: TpyType) -> bool:
    """Check if a type contains SelfType anywhere in its structure."""
    if isinstance(typ, SelfType):
        return True
    return any(_contains_self_type(inner) for inner in typ.inner_types())


def _first_escaping_raise(stmts: list[TpyStmt]) -> TpyRaise | None:
    """The first `raise` in `stmts` that is not lexically under a `try`.

    Recurses through compound-statement bodies via `sub_bodies()` but stops
    at `try` (a raise there may be caught locally) and at nested `def`s
    (their bodies report empty `sub_bodies`, so they are skipped naturally).
    """
    for stmt in stmts:
        if isinstance(stmt, TpyRaise):
            return stmt
        if isinstance(stmt, TpyTry):
            continue
        for body in stmt.sub_bodies():
            found = _first_escaping_raise(body)
            if found is not None:
                return found
    return None


def check_type_member_default(
        ctx: 'SemanticContext', expr: TpyExpr, target_type: 'TpyType | None',
        loc: object, *, target_noun: str, scope_record: str | None = None,
        compat: 'TypeCompatibility | None' = None) -> bool:
    """Validate a default that names a member of a class or enum --
    `Color.RED`, `m.Outer.Kind.A`, `Outer.LIMIT` -- against `target_type`.

    The receiver's head resolves in the DEFINING scope
    (`default_scope_name`), as CPython evaluates a default once where the
    `def` / field is; a parameter of the function never shadows it.
    An enum member or a `Final` class constant is admitted and the default
    carries the fact its printer reads (`enum_member_of` /
    `class_constant_owner`). Raises on a missing enum member, a type that
    mismatches `target_type`, or a head the class body binds to anything
    but a type before the default. Returns False when `expr` names no such
    member, so the caller applies its own handling. Shared by field- and
    parameter-default validation so the two default surfaces stay
    consistent."""
    if not isinstance(expr, TpyFieldAccess):
        return False
    path = name_path(expr.obj)
    if path is None:
        return False
    head = default_scope_name(ctx, path[0], scope_record, expr, loc)
    return _check_member_default(expr, path, head, target_type, loc,
                                 target_noun=target_noun, compat=compat)


def _check_member_default(
        expr: TpyFieldAccess, path: list[str],
        head: 'DefaultScopeName', target_type: 'TpyType | None',
        loc: object, *, target_noun: str,
        compat: 'TypeCompatibility | None') -> bool:
    """`check_type_member_default` with the receiver's head resolved."""
    ctx = head.ctx
    if head.holder is None:
        ctx.warn_import_time_read(head.module, [*path, expr.field], head.at)
    if head.holder is not None:
        if head.nested is None:
            raise SemanticError(
                f"Default {target_noun} value "
                f"'{'.'.join((*path, expr.field))}' must name an enum "
                f"member, a class constant or a module-level Final "
                f"constant" + _body_binding_note(path[0], head), loc)
    owner = _type_named(path, head)
    if owner is None:
        return False
    spelled = ".".join(path)
    if owner.kind == SymbolKind.ENUM:
        info = enum_info_of(owner.info)
        if info is not None and expr.field in info.members:
            # Whether the slot takes it is the judged default's analysis
            # (`TypeRegistrar.judge_owner`).
            expr.enum_member_of = owner.info
            return True
        raise SemanticError(
            f"'{expr.field}' is not a member of enum '{spelled}'", loc)
    holder = ctx.registry.find_class_constant_owner(owner.info, expr.field)
    if holder is None:
        return False
    if holder.type_params:
        return False
    # A class variable that is no `Final` is no constant: a parameter's
    # judgment refuses the read (`DefaultJudge._not_per_call_shape`).
    held = holder.class_constants.get(expr.field)
    if (not holder.is_final_class_constant(expr.field) and held is not None
            and target_noun == "field"):
        # A field's default is a constant: CPython binds it to the class
        # variable's value once.
        raise SemanticError(
            f"{non_constant_default_message(target_noun)}; "
            f"'{spelled}.{expr.field}' is a class variable (declare it "
            f"'{expr.field}: Final = ...' to make it a constant)", loc)
    expr.class_constant_owner = holder
    expr.default_reads_final = holder.is_final_class_constant(expr.field)
    return True


@dataclass(frozen=True)
class _ResultContract:
    """A binding's `result=` map resolved to parameter indices, one set per
    relation that stamps a fact ("none" stamps nothing)."""
    borrows: frozenset[int]
    elements: frozenset[int]
    adopts: frozenset[int]

    @property
    def declares_borrow(self) -> bool:
        return bool(self.borrows or self.elements)


class DefaultStage(Enum):
    """The order a module's (an import cycle's) defaults are judged in
    (`TypeRegistrar.resolve_defaults`): a default's owner before any slot
    copying it."""
    FIELD = auto()
    PARAM = auto()
    COPY = auto()


_DYN_ATTR_DUNDERS = ("__getattr__", "__setattr__", "__delattr__")


@dataclass
class _GeneratorPending:
    """What a module's registration leaves for its generator-ness
    (`TypeRegistrar.decide_generator_dependents`)."""
    # A def with a body declaring a protocol return, as registration
    # resolved it, with the refusal it gets unless its body yields (None
    # for an `__iter__`'s `Iterator`).
    protocol_returns: list[tuple[TpyFunction, TpyType, 'str | None',
                                 'SourceLocation | None']] = field(
        default_factory=list)
    # Free functions whose result keeps their arguments if they build a
    # frame.
    frame_retention: list[TpyFunction] = field(default_factory=list)
    # Each `typing.overload` implementation as its set is checked, with its
    # written stubs and its kind ("function" / "method"): a copy that yields
    # needs the implementation's own return to be a generator's.
    overload_impls: list[tuple[TpyFunction, list[TpyFunction], str]] = field(
        default_factory=list)
    # Default landings a declaration renders unless its call builds a
    # frame: (declaration, owner record name, the held landings per default).
    landings: list[tuple['FunctionInfo', 'str | None',
                         list[tuple[TpyExpr, list[IdentityMap]]]]] = field(
        default_factory=list)


@dataclass
class _DefaultSite:
    """One registered signature's defaults, queued for `resolve_defaults`:
    (parameter name, slot type or None, default) per parameter; the class
    whose body holds the def; whether a member default is type-checked
    against its slot; the registered signature of the `typing.overload`
    copy the site is, whose defaults are its implementation's."""
    slots: list[tuple[str, 'TpyType | None', 'TpyExpr | None']]
    scope_record: str | None
    members_typed: bool
    overload_copy: 'FunctionInfo | None' = None
    # What the defaults initialize: a function's `parameter`s or a class's
    # `field`s, whose landings every initializer of the field renders.
    noun: str = "parameter"
    # A field site's class, whose constructor the defaults are analyzed in.
    record: 'TpyRecord | None' = None
    # The signature whose C++ declaration renders the defaults it can
    # (`FunctionInfo.renders_default`); a default it does not render (a call
    # omitting it fills it) publishes no landing. None when no declaration
    # renders any: a `typing.overload` stub's or implementation's own
    # (checked where written, but only the copies' render), a protocol's --
    # and for an overload copy, whose signature is read from the registry
    # at resolution (`_registered_copy`).
    declaration: 'FunctionInfo | None' = None
    # A protocol's method signatures: a call through the protocol never
    # passes a value computed at each call, so its defaults are constants.
    protocol: bool = False
    # A parameter site's def scope (`default_scope_name`): the namespace
    # the def is written in, under a level binding its own type parameters.
    scope: Namespace | None = None

    @property
    def stage(self) -> DefaultStage:
        return (DefaultStage.COPY if self.overload_copy is not None
                else DefaultStage.FIELD if self.noun == "field"
                else DefaultStage.PARAM)


# The class macro whose classes take `field(default_factory=...)`: the
# refusal of a field default computed per construction names it as the
# remedy there, until class macros can state their own remedies.
DATACLASS_MACRO = "dataclasses.dataclass"


def _site_owner(site: _DefaultSite) -> str | None:
    """How a diagnostic names what declares the defaults of `site`: its
    function or method (`K.m`), or its class for a field."""
    if site.noun == "field" and site.record is not None:
        return site.record.name
    decl = site.declaration
    if decl is None:
        return None
    return (f"{site.scope_record.rsplit('.', 1)[-1]}.{decl.name}"
            if site.scope_record is not None else decl.name)


def _field_record(site: _DefaultSite) -> TpyRecord | None:
    """The class whose field defaults `site` holds, None for a callable's
    parameter defaults."""
    return site.record if site.noun == "field" else None


def resolve_default(ctx: 'SemanticContext', expr: TpyExpr,
                    target_type: 'TpyType | None', loc: object, *,
                    scope_record: str | None = None,
                    compat: 'TypeCompatibility | None' = None,
                    noun: str = "parameter",
                    record: TpyRecord | None = None,
                    scope: Namespace | None = None) -> set[str]:
    """Resolve a field or parameter default once, in the scope it is
    written in, as CPython evaluates it at the `def` / class body: every
    leaf of the expression gets the referent the analyzer's judgment, the
    call-site fill, the C++ default and the interop glue read, whatever
    scope they are in. A name (`default_referent`) is a class constant of
    `scope_record`'s body, else a module variable defined here or a
    `Final` one imported; a dotted leaf is an enum member or class
    constant (`check_type_member_default`) or a module's variable
    (`module_var_access`). An operator's operands, a composite's parts
    (`default_parts_copy`) and a call's arguments resolve the same way; a
    call's callee to the class it names here (`_callee_referent`), a
    dotted one to a module's class, and an attribute or method of any
    other receiver through its receiver; a function, static method or
    method callee stays unresolved, its call refused by the judgment
    (`DefaultJudge._not_per_call_shape`). Every name -- a bare leaf, a
    callee, a dotted receiver's head -- resolves through
    `default_scope_name` (in the def scope `scope` of a parameter
    default). Raises when a leaf names nothing a default may.
    Returns the modules defining the referents the default reads or
    calls."""
    done = _referent_modules(expr)
    if done is not None:
        # Resolved already, where it is written: a holder in another module
        # shares the expression (a dataclass child's `__init__` takes its
        # parent's field defaults).
        return done

    def again(e: TpyExpr) -> set[str]:
        return resolve_default(ctx, e, None, loc, scope_record=scope_record,
                               noun=noun, record=record, scope=scope)

    if isinstance(expr, TpyName):
        head = default_scope_name(ctx, expr.name, scope_record, expr, loc,
                                  scope=scope)
        referent = _name_referent(expr.name, head, noun)
        if referent is None:
            raise ctx.error(
                f"Default {noun} value '{expr.name}' must be a module-level "
                f"Final constant"
                + _body_binding_note(expr.name, head, suggest_final=True),
                expr)
        expr.default_referent = referent
        return _referent_modules(expr) or set()
    if isinstance(expr, TpyFieldAccess):
        path = name_path(expr.obj)
        head = (default_scope_name(ctx, path[0], scope_record, expr, loc,
                                   scope=scope)
                if path is not None else None)
        if head is None or _reads_value(head):
            # An attribute of a value (`Loc(4).v`, `limit.real`).
            return again(expr.obj)
        if _check_member_default(expr, path, head, target_type, loc,
                                 target_noun=noun, compat=compat):
            return _referent_modules(expr) or set()
        spelled = ".".join(name_path(expr) or (expr.field,))
        # A class-body head here is a nested type, never a module.
        module = (head.ctx.module_of_bound_path(head.module, path[0],
                                                path[1:])
                  if head.holder is None else None)
        var = (ctx.registry.module_variable(module, expr.field)
               if module is not None else None)
        if var is None and isinstance(expr.obj, TpyFieldAccess):
            # An attribute of a dotted value (`defs.BASE.ms`,
            # `Color.RED.value`), the receiver resolved as a default.
            return again(expr.obj)
        if var is None:
            raise SemanticError(
                f"default value '{spelled}' is not a resolvable enum member",
                loc)
        if not var.is_final and noun == "field":
            raise SemanticError(
                f"Default {noun} value '{spelled}' must be a "
                f"module-level Final constant", loc)
        expr.module_var_access = (module, expr.field)
        expr.default_reads_final = var.is_final
        return {module}
    if isinstance(expr, (TpyCall, TpyMethodCall)):
        imported = expr.resolved_import
        if (imported is not None and ctx.macro_registry is not None
                and ctx.macro_registry.get_export(*imported) is not None):
            mod, name = imported
            reg = ctx.macro_registry
            if (reg.get_call_macro(mod, name) is not None
                    or reg.get_resolver_macro(mod, name) is not None):
                # A call macro or resolver is a call here, as its written
                # expansion would be.
                if record is not None:
                    raise non_constant_field_default_error(record, loc)
                raise SemanticError(non_constant_default_message(noun), loc)
            raise SemanticError(
                f"{mod}.{name}() can only be used in classes decorated with "
                f"a macro from '{mod}'", loc)
        out: set[str] = set()
        if (isinstance(expr, TpyCall) and isinstance(expr.func, TpyName)
                and expr.func.default_referent is None):
            head = default_scope_name(ctx, expr.func.name, scope_record,
                                      expr.func, loc, scope=scope,
                                      called=expr)
            expr.func.default_referent = _callee_referent(
                expr.func, head, noun)
        if isinstance(expr, TpyCall) and isinstance(expr.func, TpyName):
            out |= _callee_modules(ctx, expr.func.default_referent)
        if isinstance(expr, TpyMethodCall):
            out |= _resolve_method_callee(ctx, expr, scope_record, loc, noun,
                                          again, scope)
        callee = expr.func if isinstance(expr, TpyCall) else expr
        ref = getattr(callee, "default_referent", None)
        home = home_of(callee)
        if (home is not None and home.ctx is not ctx and ref is not None
                and ref.callee is DefaultCallee.UNBOUND):
            # The call's own analysis would ask this module.
            raise ctx.error(
                f"Unknown function or type: '{expr.func_name}'"
                if isinstance(expr, TpyCall)
                else f"Undefined variable: '{name_path(expr.obj)[0]}'", expr)
        for arg in (*expr.args, *expr.kwargs.values()):
            out |= again(arg)
        return out
    if isinstance(expr, TpyUnaryOp):
        return again(expr.operand)
    if isinstance(expr, TpyBinOp):
        return again(expr.left) | again(expr.right)
    out = set()
    for part in expr.children():
        out |= again(part)
    return out


def _reads_value(head: DefaultScopeName) -> bool:
    """Whether a dotted default's head names a value -- a module variable
    or a class constant -- whose attribute or method the default reads,
    rather than a module, a class or an enum it names a member of."""
    if head.holder is not None:
        return head.body in (BodyBinding.FINAL_CONSTANT, BodyBinding.CONSTANT)
    return (head.module is not None
            and head.module.kind == BindingKind.VARIABLE)


def _resolve_method_callee(ctx: 'SemanticContext', expr: TpyMethodCall,
                           scope_record: str | None, loc: object, noun: str,
                           again: 'Callable[[TpyExpr], set[str]]',
                           scope: Namespace | None) -> set[str]:
    """Resolve the callee of a method call in a default where it is
    written (`TpyMethodCall.default_referent`): a class or enum it
    constructs (`m.Point(...)`, `DefaultCallee.CLASS`); else a module's
    function (`m.make()`), a static method of a class or enum
    (`Loc.zero()`) or a method of the value its receiver is
    (`Loc(4).scaled(2)`, the receiver resolved as a default), each a
    `DefaultCallee.FUNCTION` the judgment refuses calling; or a head bound
    to nothing (`DefaultCallee.UNBOUND`). Returns the modules defining
    what it calls."""
    path = name_path(expr.obj)
    if path is None:
        expr.default_referent = DefaultReferent(
            callee=DefaultCallee.FUNCTION)
        return again(expr.obj)
    head = default_scope_name(ctx, path[0], scope_record, expr, loc,
                              scope=scope)
    if (expr.default_referent is None
            or expr.default_referent.callee is not DefaultCallee.CLASS):
        built = _type_named([*path, expr.method], head)
        if built is not None:
            expr.default_referent = DefaultReferent(
                ctor=_type_binding(built), callee=DefaultCallee.CLASS)
    if (expr.default_referent is not None
            and expr.default_referent.callee is DefaultCallee.CLASS):
        if head.holder is None:
            head.ctx.warn_import_time_read(head.module, [*path, expr.method],
                                           head.at)
        return _callee_modules(ctx, expr.default_referent)
    if head.holder is None and head.module is None:
        expr.default_referent = DefaultReferent(callee=DefaultCallee.UNBOUND)
        return set()
    module = (head.ctx.module_of_bound_path(head.module, path[0], path[1:])
              if head.holder is None else None)
    owner = _type_named(path, head) if module is None else None
    if module is not None or owner is not None:
        expr.default_referent = DefaultReferent(
            callee=DefaultCallee.FUNCTION, ctor=(
                _type_binding(owner) if owner is not None else
                NameBinding(BindingKind.IMPORTED_NAME, expr.method,
                            import_source=(module, expr.method))))
        return set()
    if _reads_value(head) or isinstance(expr.obj, TpyFieldAccess):
        # A method of a value (`limit.bit_length()`, `vals.v.get()`): the
        # receiver is stamped where it is written.
        expr.default_referent = DefaultReferent(
            callee=DefaultCallee.FUNCTION)
        return again(expr.obj)
    if head.holder is not None:
        # The class body's own binding of the head: what it calls there
        # is no class constructor.
        raise SemanticError(
            non_constant_default_message(noun)
            + _body_binding_note(path[0], head), _leaf_at(expr, loc))
    expr.default_referent = DefaultReferent(callee=DefaultCallee.FUNCTION)
    return set()


def _callee_modules(ctx: 'SemanticContext',
                    ref: 'DefaultReferent | None') -> set[str]:
    """The module defining the class a default's call constructs
    (`_callee_referent`); none for a builtin."""
    if ref is None or ref.ctor is None:
        return set()
    record = ctx.class_of_binding(ref.ctor)
    return {_record_module(record)} if record is not None else set()


def _referent_modules(leaf: TpyExpr) -> set[str] | None:
    """The module defining the referent a resolved default leaf reads, from
    its stamp; None when the leaf carries none."""
    if isinstance(leaf, TpyName):
        ref = leaf.default_referent
        if ref is None or (ref.module_var is None
                           and ref.class_owner is None):
            # Unstamped, or a callee's stamp.
            return None
        if ref.module_var is not None:
            return {ref.module_var[0]}
        assert ref.class_owner is not None
        return {_record_module(ref.class_owner)}
    if not isinstance(leaf, TpyFieldAccess):
        return None
    if leaf.module_var_access is not None:
        return {leaf.module_var_access[0]}
    if leaf.class_constant_owner is not None:
        return {_record_module(leaf.class_constant_owner)}
    if leaf.enum_member_of is not None:
        info = enum_info_of(leaf.enum_member_of)
        return ({info.module_name}
                if info is not None and info.module_name is not None
                else set())
    return None


def _record_module(record: RecordInfo) -> str:
    return record.defining_module or record.module or ""


@dataclass(frozen=True)
class DefaultScopeName:
    """What a name read in a parameter default binds where the default is
    written (`default_scope_name`): a binding the class body holding the
    def makes before the default (`holder`, `body`), else the module's
    binding of it (`module`: its own, an import or a builtin; None when
    nothing binds it). A nested type's binding is `nested`. It is written
    in the module of `ctx`, at `at`."""
    ctx: 'SemanticContext'
    holder: RecordInfo | None = None
    body: BodyBinding | None = None
    module: NameBinding | None = None
    nested: SymbolBinding | None = None
    at: 'SourceLocation | None' = None


def default_scope_name(ctx: 'SemanticContext', name: str,
                       scope_record: str | None, leaf: TpyExpr,
                       loc: object, *,
                       scope: Namespace | None = None,
                       called: 'TpyCall | None' = None) -> DefaultScopeName:
    """Resolve `name`, the head of `leaf` in a default at `loc`, where it is
    written -- in this module (in the body of class `scope_record`, when
    given), or at its `Home` when a macro placed it here -- as CPython
    evaluates the default once at the `def`: what that class body binds
    before it -- not a base's binding, which a class body does not see,
    nor one made later -- else the module's binding. A class-body binding
    is final: whatever it binds, the default never reaches the module's
    binding of the same name. The one resolver every default leaf -- a
    bare name, a constructor callee, a dotted receiver's head -- goes
    through; each admits or rejects by the binding's kind. A type
    parameter bound where the default is written -- for a parameter
    default, in `scope`, the namespace its def is written in; for a field
    default, its class's -- is no value a default may read, nor a class a
    parameter default may call (`called`, the call `name` is the callee
    of). A name spelled like one of the def's own type parameters
    (`scope`'s innermost level, when it binds a function's) is refused
    whatever binds it: CPython reads it in the scope that runs the `def`,
    whose bindings at that moment TPy does not model. A refusal is at `leaf`
    here, wherever it is written."""
    here = at = _leaf_at(leaf, loc)
    if (home := home_of(leaf)) is not None:
        ctx, scope_record, at, scope = home.ctx, home.cls, home.at, None
    own = (scope if scope is not None
           and isinstance(scope.type_params_of, TpyFunction) else None)
    if own is not None and own.has_local(name):
        if ctx.global_ns.lookup(name) is not None:
            # CPython would read that outer binding and run the default.
            raise SemanticError(
                f"A default may not use the name `{name}` of this "
                f"function's type parameter (TPy cannot tell it from the "
                f"outer `{name}`); rename one of them.", here)
        raise SemanticError(_type_param_default(
            name, own.type_params_of.name, called), here)
    holder = (ctx.registry.get_record(scope_record)
              if scope_record is not None else None)
    if holder is not None and binds_in_class_body(holder, name, at):
        return dc_replace(body_binding(ctx, holder, name), at=at)
    ns = (scope if scope is not None
          else ctx.type_param_levels(ctx.global_ns, holder))
    where = ns.parent if own is not None and ns.parent is not None else ns
    found, level = where.lookup_owned(name)
    if type_param_kind(found) is not None and level is not None:
        call = called if scope is not None else None
        raise SemanticError(_type_param_default(
            name, level.type_params_of.name, call, of_call=level is where),
            here)
    bound = ctx.global_ns.lookup(name)
    assert ctx.module_bindings is not None
    if bound is None and any(
            b.kind is RunBindingKind.IMPORT
            for b in ctx.module_bindings.of(name)):
        # `import pkg.sub`, bound under its whole name, binds `pkg`.
        bound = NameBinding(BindingKind.MODULE, name)
    return DefaultScopeName(ctx, module=bound, at=at)


def _type_param_default(name: str, owner: str, call: 'TpyCall | None', *,
                        of_call: bool = True) -> str:
    """The refusal of a default naming type parameter `name` (of `owner`):
    a parameter default calling it (`call`) constructs the call's type
    argument (`of_call`: the def's, its class's or protocol's) or an
    enclosing generic's parameter; any other read is no value."""
    if call is None:
        return type_param_here(
            name, owner, "; a default must be a module-level Final constant")
    what = (f"the call's type argument `{name}`" if of_call
            else f"the type parameter `{name}` of `{bare_name(owner)}`")
    spelled = f"{name}(...)" if call.args or call.kwargs else f"{name}()"
    return (f"A parameter default cannot construct {what}; CPython "
            f"evaluates `{spelled}` when it defines the function. Pass the "
            f"value explicitly.")


def body_binding(ctx: 'SemanticContext', holder: RecordInfo,
                 name: str) -> DefaultScopeName:
    """What the body of class `holder` binds `name` to (it binds it)."""
    if name in holder.class_constants:
        return DefaultScopeName(
            ctx, holder=holder,
            body=(BodyBinding.FINAL_CONSTANT
                  if holder.is_final_class_constant(name)
                  else BodyBinding.CONSTANT))
    if holder.get_method_overloads(name):
        return DefaultScopeName(ctx, holder=holder, body=BodyBinding.METHOD)
    nested = resolve_type_path(ctx, ctx.module_name, f"{holder.name}.{name}",
                               [])
    if nested is not None:
        return DefaultScopeName(ctx, holder=holder, body=BodyBinding.TYPE,
                                nested=nested)
    return DefaultScopeName(ctx, holder=holder, body=BodyBinding.FIELD)


def _leaf_at(leaf: TpyExpr, enclosing: object) -> 'SourceLocation | None':
    """Where a default's leaf is read: its own location, else the
    enclosing default's (a macro-synthesized callee carries none)."""
    if leaf.loc is not None:
        return leaf.loc
    return enclosing if isinstance(enclosing, SourceLocation) else None


def _body_binding_note(name: str, head: DefaultScopeName, *,
                       suggest_final: bool = False) -> str:
    """The rejection's pointer at the class-body binding a default reads,
    which a reader would otherwise take for the module's of that name."""
    return body_binding_note(name, head.body, before="the default",
                             suggest_final=suggest_final)


def _name_referent(name: str, head: DefaultScopeName,
                   noun: str = "parameter") -> DefaultReferent | None:
    """What a bare name in a default names (`head`, from
    `default_scope_name`), and whether it is `Final`: a class constant of
    the class body (a `Final` one or a `ClassVar`), else a global of this
    module or one imported into it (by its defining module). A
    parameter's non-Final variable or ClassVar is named too, for its
    judgment to refuse the read by name
    (`DefaultJudge._not_per_call_shape`); a field's is not. None for
    anything else: a class-body method or field, a name that is no
    variable."""
    ctx = head.ctx
    per_use = noun != "field"
    if head.holder is not None:
        final = head.body is BodyBinding.FINAL_CONSTANT
        return (DefaultReferent(class_owner=head.holder, final=final)
                if final or (per_use and head.body is BodyBinding.CONSTANT)
                else None)
    if head.module is None or head.module.kind != BindingKind.VARIABLE:
        return None
    if name in ctx.final_globals:
        return DefaultReferent(module_var=(ctx.cpp_module_name, name),
                               final=True)
    imp = lookup_imported(ctx.module_attributes, name, SymbolKind.VARIABLE)
    if imp is not None:
        var = ctx.registry.module_variable(*imp)
        final = var is not None and var.is_final
        return (DefaultReferent(module_var=imp, final=final)
                if final or per_use else None)
    if not per_use:
        return None
    return DefaultReferent(module_var=(ctx.cpp_module_name, name))


def _callee_referent(func: TpyName, head: DefaultScopeName,
                     noun: str = "parameter") -> DefaultReferent:
    """What the callee of a call in a default calls (`head`, from
    `default_scope_name`): the class it constructs or the module-level,
    imported or builtin function it calls (`DefaultCallee.FUNCTION`, whose
    call the judgment refuses: `DefaultJudge._not_per_call_shape`, a
    field's `default_factory` in `DefaultJudge.analyze`), as the binding
    the call is dispatched on wherever it is filled; a name bound to
    nothing is `UNBOUND`, which the call's own analysis reports. Raises
    the non-constant-default rejection when the class body binds the name
    there to anything but a class, or when the module binds it to anything
    else that is called (a variable)."""
    ctor = _class_callee(func.name, head)
    if ctor is not None:
        return DefaultReferent(ctor=ctor, callee=DefaultCallee.CLASS)
    if head.holder is not None:
        if (head.body is BodyBinding.METHOD and noun != "field"
                and home_of(func) is None):
            raise SemanticError(per_call_refusal(f"calls '{func.name}'"),
                                func.loc)
        raise SemanticError(
            non_constant_default_message(noun)
            + _body_binding_note(func.name, head), func.loc)
    if head.module is None:
        return DefaultReferent(callee=DefaultCallee.UNBOUND)
    if head.ctx.functions_of_binding(head.module) is None:
        raise SemanticError(non_constant_default_message(noun), func.loc)
    return DefaultReferent(callee=DefaultCallee.FUNCTION, ctor=head.module)


def _class_callee(name: str, head: DefaultScopeName) -> NameBinding | None:
    """The binding of the class callee `name` of a default constructs
    (`head`, from `default_scope_name`); None when it binds no class
    there (nothing, a method, a function)."""
    if head.holder is not None:
        nested = head.nested
        if nested is None or nested.kind != SymbolKind.RECORD:
            return None
        return NameBinding(kind=BindingKind.RECORD, name=name,
                           record_info=nested.info)
    if head.module is None:
        return None
    ref = head.ctx.type_ref_bound_path(head.module, [name])
    if ref is None or ref.kind != SymbolKind.RECORD:
        return None
    return head.module


def _body_locs(record: TpyRecord) -> dict[str, 'SourceLocation | None']:
    """`RecordInfo.body_locs` of `record`; read before its class constants
    are partitioned out of its fields."""
    bindings = [
        *((bare_name(n.name), n.loc)
          for n in (*record.nested_records, *record.nested_enums)),
        *((m.name, m.loc) for m in record.methods),
        *((f.name, f.loc) for f in record.fields
          if f.default_expr is not None)]
    locs: dict[str, 'SourceLocation | None'] = {}
    for name, loc in sorted(bindings, key=lambda b: (b[1].line, b[1].column)
                            if b[1] is not None else (0, 0)):
        locs.setdefault(name, loc)
    return locs


def referent_type(ctx: 'SemanticContext', *,
                  module_var: tuple[str, str] | None = None,
                  class_owner: 'RecordInfo | None' = None,
                  member: str = "") -> 'TpyType | None':
    """The type a read of a default's referent has: a module variable's
    (this module's from its own namespace, which a module publishes only
    after its top-level statements ran) or class constant `member` of
    `class_owner`."""
    if class_owner is not None:
        cc = class_owner.class_constants.get(member)
        return cc.type if cc is not None else None
    if module_var is None:
        return None
    module, name = module_var
    if module == ctx.cpp_module_name:
        binding = ctx.global_ns.lookup(name)
        return binding.type if binding is not None else None
    var = ctx.registry.module_variable(module, name)
    return var.type if var is not None else None


def field_hole_type(ctx: 'SemanticContext', default: TpyExpr,
                    scope_record: str | None) -> 'TpyType | None':
    """The type a field's `_` takes from its default before the analyzer
    judges it, as far as the early typer names it: a literal, integer
    literal arithmetic, a unary operator typed by the analyzer's rule, and
    as a leaf -- the whole default or an operand -- a call typed by the
    class its callee resolves to where the class body runs, an enum member,
    or a `Final` constant of the class (by its bare name where the body
    binds it before the default, or through its class). None for anything
    else (None alone, a module `Final` typed only later)."""
    at = default.loc

    def leaf_type(e: TpyExpr) -> 'TpyType | None':
        if isinstance(e, TpyFieldAccess):
            if e.enum_member_of is None and e.class_constant_owner is None:
                check_type_member_default(ctx, e, None, at,
                                          target_noun="field",
                                          scope_record=scope_record)
            if e.enum_member_of is not None:
                return e.enum_member_of
            if e.class_constant_owner is not None:
                return referent_type(ctx, class_owner=e.class_constant_owner,
                                     member=e.field)
            return None
        if isinstance(e, TpyName):
            head = default_scope_name(ctx, e.name, scope_record, e, at)
            if (head.holder is not None
                    and head.body is BodyBinding.FINAL_CONSTANT):
                return referent_type(ctx, class_owner=head.holder,
                                     member=e.name)
            return None
        path = (name_path(e.func) if isinstance(e, TpyCall)
                else [*(name_path(e.obj) or ()), e.method]
                if isinstance(e, TpyMethodCall)
                and name_path(e.obj) is not None else None)
        if (path is None
                or getattr(e, "double_star_unpack", None) is not None
                or getattr(e, "subscript_callee", None) is not None
                or e.type_args):
            return None
        head = default_scope_name(ctx, path[0], scope_record,
                                  e.func if isinstance(e, TpyCall) else e, at)
        if module_function_callee(path, head):
            return None
        record = default_callee_class(path, head)
        if record is None or not record.builtin_type_key:
            return None
        built = builtin_modules.get_builtin_type_obj(record.builtin_type_key)
        return built if built is not None and is_numeric_type(built) else None

    expr = peel_coerce(default)
    if isinstance(expr, TpyNoneLiteral):
        return None
    return const_expr_type(expr, ctx.unaryop_result, leaf_type)


def _resolved_ctor_type(ctx: 'SemanticContext',
                        expr: 'TpyCall | TpyMethodCall') -> 'TpyType | None':
    """The builtin numeric class the resolved callee of constructor default
    `expr` builds (`DefaultReferent.ctor`), else None."""
    callee = expr.func if isinstance(expr, TpyCall) else expr
    ref = getattr(callee, "default_referent", None)
    if ref is None or ref.ctor is None:
        return None
    record = (ref.ctor.record_info if ref.ctor.record_info is not None
              else ctx.class_of_binding(ref.ctor))
    if record is None or not record.builtin_type_key:
        return None
    built = builtin_modules.get_builtin_type_obj(record.builtin_type_key)
    return built if built is not None and is_numeric_type(built) else None


def module_function_callee(path: list[str], head: DefaultScopeName) -> bool:
    """Whether default callee `path` (`head`, from `default_scope_name`)
    names a function of the module it is written in, whose
    signature is registered only after the classes, so a class body's
    default knows it only by name (`SemanticContext.module_def_names`)."""
    return (len(path) == 1 and head.holder is None
            and path[0] in head.ctx.module_def_names)


def non_constant_field_default_error(record: TpyRecord,
                                     loc: object) -> SemanticError:
    """The refusal of a field default computed per construction, which
    CPython evaluates once, as the class is created: the remedy computes it
    per instance."""
    # Asked before the class macros apply too.
    dataclass = (DATACLASS_MACRO in record.applied_macros
                 or any(q == DATACLASS_MACRO for q, _ in record.pending_macros))
    remedy = ("use field(default_factory=...)" if dataclass
              else "compute it in '__init__'")
    return SemanticError(
        f"{non_constant_default_message('field')}; {remedy}", loc)


def _calls_code(ctx: 'SemanticContext', default: TpyExpr,
                scope_record: str) -> bool:
    """Whether field default `default` calls a function or constructs a
    class other than a number, its callees resolved where the class body
    runs (`_callee_referent`, `_resolve_method_callee`), as no field
    default may. Asked while classes register: a module function is known
    by name only, and nothing else of the default is resolved, as a module
    `Final` is typed only later."""
    found = False

    def visit(e: TpyExpr) -> bool:
        nonlocal found
        ref: DefaultReferent | None = None
        if isinstance(e, TpyCall) and isinstance(e.func, TpyName):
            head = default_scope_name(ctx, e.func.name, scope_record, e.func,
                                      default.loc)
            if module_function_callee([e.func.name], head):
                found = True
                return False
            e.func.default_referent = ref = _callee_referent(e.func, head,
                                                             "field")
        elif isinstance(e, TpyMethodCall):
            _resolve_method_callee(ctx, e, scope_record, default.loc,
                                   "field", lambda _e: set(), None)
            ref = e.default_referent
        if ref is not None and ref.callee is DefaultCallee.FUNCTION:
            found = True
        elif (ref is not None and ref.ctor is not None
              and _resolved_ctor_type(ctx, e) is None):
            # An enum's call converts a value, as a number's does.
            found = (ref.ctor.record_info is not None
                     or ctx.class_of_binding(ref.ctor) is not None)
        return not found

    walk_expr_tree(default, visit)
    return found


def default_callee_class(path: list[str],
                         head: DefaultScopeName) -> RecordInfo | None:
    """The class the default callee spelled `path` (`Point`, `m.Point`,
    a nested `A.B` the class body binds `A` of) names where the class body
    runs, its head bound to `head` (from `default_scope_name`;
    `_class_callee` for a bare name); None when it names no class."""
    ref = _type_named(path, head)
    return ref.info if ref is not None and ref.kind == SymbolKind.RECORD else None


def _type_named(path: list[str],
                head: DefaultScopeName) -> SymbolBinding | None:
    """The class or enum `path` names where the default is written, its
    head bound to `head` (from `default_scope_name`)."""
    if head.holder is None:
        return (head.ctx.type_ref_bound_path(head.module, path)
                if head.module is not None else None)
    if head.nested is None or len(path) == 1:
        return head.nested
    return resolve_type_path(head.ctx, head.nested.defining_module,
                             head.nested.canonical_name, path[1:])


def _type_binding(ref: SymbolBinding) -> NameBinding:
    """The binding a call reaching class or enum `ref` is dispatched on."""
    if ref.kind == SymbolKind.ENUM:
        return NameBinding(BindingKind.ENUM, ref.info.name,
                           enum_type=ref.info)
    return NameBinding(BindingKind.RECORD, ref.info.name,
                       record_info=ref.info)


def enum_default_matches_field(field_type: TpyType,
                               member_info: EnumInfo) -> bool:
    """True if `field_type` admits an enum-member default of `member_info`.

    Walks Optional/Union wrappers so `c: Color | None = Color.RED` is still
    accepted; bare non-enum field types yield False. EnumInfo identity is
    canonical per enum (one TypeDef payload), so `is` distinguishes
    `Color` from a same-shaped sibling enum."""
    if enum_info_of(field_type) is member_info:
        return True
    return any(enum_default_matches_field(inner, member_info)
               for inner in field_type.inner_types())


def is_extern_call(expr: 'TpyExpr | None', name: str) -> bool:
    """Whether `expr` calls `tpy.extern.<name>`, bare or dotted."""
    return (isinstance(expr, (TpyCall, TpyMethodCall))
            and expr.resolved_import == ("tpy.extern", name))


def is_native_field_call(expr: 'TpyExpr | None') -> bool:
    """Whether field default `expr` is a `native_field(...)` binding, which
    names a C++ member instead of giving a value."""
    return is_extern_call(expr, "native_field")


def constant_storage_type(ctx: 'SemanticContext', inner: TpyType,
                          is_final: bool,
                          at: 'TpyStmt | SourceLocation | None') -> TpyType:
    """The storage type of a constant declaring `inner`: for a `Final`,
    a `str` is a view (string literals have static lifetime, so constexpr
    storage is sound); a mutable ClassVar can store a view into a
    temporary, so its str/StrView are refused, never rewritten. The type
    must be one the constant's form supports."""
    if is_final:
        storage = final_type_str_to_strview(inner)
        if not is_final_allowed_inner(storage):
            raise ctx.error_at(
                f"Final[{inner}] is not supported; {FINAL_INNER_TYPE_ERROR}",
                at)
        return storage
    if not is_classvar_allowed_inner(inner):
        raise ctx.error_at(
            f"ClassVar[{inner}] is not supported; {CLASSVAR_INNER_TYPE_ERROR}",
            at)
    return inner


@provides(FieldInfo.written_type)
def publish_written_type(ctx: 'SemanticContext', cc: FieldInfo,
                         written: TpyType) -> None:
    """Publish class constant `cc`'s written type, once its type is
    settled: at its class's registration when spelled, by the constants
    step when filled from its value -- both before the module's
    `signatures` seal."""
    assert ctx.completed_phase < Seal.SIGNATURES.phase, ctx.completed_phase
    with at_seal(seal_instance(Seal.SIGNATURES, ctx.module_name,
                               ctx.cpp_module_name)):
        FieldInfo.written_type.publish(cc, written)


@provides(ConstantDecl.folded_value, FieldInfo.constant_value)
def publish_constant_value(ctx: 'SemanticContext', decl: ConstantDecl,
                           init: TpyExpr, declared: TpyType,
                           cc: FieldInfo | None = None) -> None:
    """Publish the folded value of compile-time `Final` `decl` (a class
    constant's on its field `cc` too) from its typed initializer `init`,
    landed in its declared type; nothing when it folds to none."""
    value, _ref = constant_value(init, ctx.get_expr_type,
                                 ctx.constant_ref_value)
    bare = unwrap_readonly(declared)
    if is_number(value) and is_number_slot(bare):
        value = lands_in(value, bare)
    if value is NO_VALUE:
        return
    with at_seal(seal_instance(Seal.SIGNATURES, ctx.module_name,
                               ctx.cpp_module_name)):
        ConstantDecl.folded_value.publish(decl, value)
        if cc is not None:
            FieldInfo.constant_value.publish(cc, value)


def build_record_self_type(record: 'TpyRecord | RecordInfo',
                           qname: str | None = None) -> NominalType:
    """Build a NominalType representing Self for a record, preserving type param kinds.

    `qname` is the record's module-qualified name (from RecordInfo.qualified_name);
    when provided, the resulting NominalType carries `_module_qname` so the
    TypeDef-backed `is_user_record` resolves on `self`-typed references.
    """
    if record.type_params:
        bounds = ref_bounds(getattr(record, "type_param_bounds", None))
        type_args = tuple(
            TypeParamRef(
                name=tp,
                bound=bounds.get(tp),
                kind=record.type_param_kinds[i] if i < len(record.type_param_kinds) else TypeParamKind.TYPE,
            )
            for i, tp in enumerate(record.type_params)
        )
        return NominalType(record.name, type_args, _module_qname=qname)
    return NominalType(record.name, _module_qname=qname)


def ref_bounds(bounds: 'Mapping[str, object] | None',
               names: 'Iterable[str] | None' = None) -> 'dict[str, NominalType]':
    """The type-parameter bounds a signature ref carries: the nominal ones
    (a bound naming another type parameter is no fact a ref can hold),
    restricted to `names` when given."""
    keep = None if names is None else set(names)
    return {n: b for n, b in (bounds or {}).items()
            if isinstance(b, NominalType) and (keep is None or n in keep)}


def declaration_bound_scope(type_params: 'list[str] | None',
                            bounds: 'dict[str, TpyType]',
                            enclosing: 'dict[str, TpyType] | None' = None,
                            ) -> 'dict[str, tuple[TpyType, ...]]':
    """Each type parameter's known bounds in a declaration: its enclosing
    class's, then its own resolved `bounds`. A method re-declaring a class
    type parameter names the class's (a per-method bound,
    `def same[T: Equatable](...)` in `class V[T: ValueType]`), so it holds
    both. Every bound is kept, a type-parameter bound (`U: T`) included."""
    out = {n: (b,) for n, b in (enclosing or {}).items()}
    own = set(type_params or ())
    for n, b in bounds.items():
        if n in own:
            out[n] = out.get(n, ()) + (b,)
    return out


def _unshadowed_bounds(class_bounds: 'dict[str, NominalType] | None',
                       method_type_params: 'list[str] | None',
                       method_bounds: dict
                       ) -> 'dict[str, NominalType]':
    """The class's type-parameter bounds a method's signature carries: a
    type parameter the method declares itself shadows the class's and
    carries its own bound, or none (`def take[T](...)` in
    `class V[T: ValueType]`)."""
    own = set(method_type_params or ())
    out = {n: b for n, b in (class_bounds or {}).items() if n not in own}
    out.update(ref_bounds(method_bounds, own))
    return out


def receiver_self_type(record: 'TpyRecord | RecordInfo', registry) -> TpyType:
    """The type `self` and `Self` name in a method of `record`: the record's
    own Self type, or the enum for an enum's companion record."""
    if record.enum_companion_of is not None:
        enum_t = registry.get_enum(record.enum_companion_of)
        assert enum_t is not None, record.enum_companion_of
        return enum_t
    info = registry.get_record(record.name)
    return build_record_self_type(
        record, qname=info.qualified_name() if info is not None else None)


def _validate_dyn_dunder_kind(record: 'TpyRecord', dunder_name: str) -> object:
    """D16 Phase 4: reject decorator/kind forms that don't make sense for the
    dynamic-attribute dunders. Returns the method's source location (or
    `record.loc` when the dunder isn't on the class) so callers can reuse it
    without a second `record.methods` scan.
    """
    method = next((m for m in record.methods if m.name == dunder_name), None)
    if method is None:
        return record.loc
    loc = method.loc
    # @native records are owned by hand-written C++; mixing dyn-attr dunders
    # with native record shape is out of scope (see DYNAMIC_ATTRS_DESIGN.md).
    from ..parse import RecordLinkage
    if record.linkage != RecordLinkage.DEFAULT:
        raise SemanticError(
            f"{dunder_name} cannot be declared on @native records", loc)
    if method.is_staticmethod:
        raise SemanticError(f"{dunder_name} cannot be a @staticmethod", loc)
    if method.is_property_getter or method.is_property_setter:
        raise SemanticError(f"{dunder_name} cannot be a @property", loc)
    if method.is_overload_stub:
        form = ("overload" if method.overload_stub is not None
                else method.overload_form.value)
        raise SemanticError(f"{dunder_name} cannot be @{form}", loc)
    if method.error_return:
        raise SemanticError(f"{dunder_name} cannot use @error_return", loc)
    return loc


def _is_valid_dyn_getattr_return(ret: TpyType) -> bool:
    """D16 Phase 1: __getattr__ return type allow-list.

    Allowed: value types (primitives, char, str, BigInt, tuples, value-type
    user records), Any, or Own[T]. Bare reference types (non-value records,
    list/dict/set/bytes/bytearray) and views (Span/Ptr/Ref/StrView/BytesView)
    are rejected -- the dunder body computes a result with no place to borrow
    from.
    """
    if isinstance(ret, AnyType):
        return True
    if isinstance(ret, OwnType):
        return True
    if isinstance(ret, (PtrType, RefType)):
        return False
    if is_borrowing_view_type(ret):
        return False
    return ret.is_value_type()


def macro_origin_phrase(init_method: TpyFunction) -> str:
    return (f"'@{init_method.macro_origin}'" if init_method.macro_origin
            else "a macro")


def skipped_base_ctor_error(registry: 'TypeRegistry', child: str,
                            base: NominalType, init_method: TpyFunction,
                            single_base: bool) -> str | None:
    """The diagnostic for a child `__init__` (hand-written or
    macro-synthesized) that leaves direct base `base` to its C++ default
    constructor when it has none, else None."""
    if cpp_default_init(base) is not CppDefaultInit.NONE:
        return None
    base_rec = registry.get_record_for_type(base)
    assert base_rec is not None
    n = base_rec.name
    reason = cpp_default_init_blocker(base)
    call = ("'super().__init__(...)'" if single_base
            else f"'{n}.__init__(self, ...)'")
    # Advising a call to an `__init__` the base does not have would send the
    # user to a second error.
    has_init = registry.init_owner(base_rec) is not None
    if init_method.is_macro_generated:
        origin = macro_origin_phrase(init_method)
        fix = (f"Either give '{n}' a zero-argument form, or write an explicit "
               f"'__init__' on '{child}' that calls {call}." if has_init
               else f"Either give '{n}' field defaults, or give it an "
               f"'__init__' and call it from an explicit '__init__' on "
               f"'{child}'.")
        return (f"the '__init__' synthesized by {origin} for '{child}' does "
                f"not initialize parent class '{n}', but '{n}' cannot be "
                f"constructed without arguments ({reason}). {fix}")
    if has_init:
        if single_base:
            call += f" (or '{n}.__init__(self, ...)')"
        fix = f"Call {call} as its first statement."
    else:
        fix = (f"Give '{n}' field defaults, or an '__init__' for "
               f"'{child}.__init__' to call.")
    return (f"'{child}.__init__' does not initialize base '{n}', but '{n}' "
            f"cannot be constructed without arguments ({reason}), so the "
            f"inherited fields are left uninitialized. {fix}")


def skipped_base_init_warning(registry: 'TypeRegistry', child_info: RecordInfo,
                              base: NominalType, init_method: TpyFunction,
                              single_base: bool) -> str | None:
    """The warning for a child `__init__` (hand-written or macro-synthesized)
    that skips the initializer it owes direct base `base`
    (`BaseInitDuty.CALL`); None when the base cannot be built without the
    call (`skipped_base_ctor_error` then applies). The text states only
    what TPy does, which holds for every base shape: what CPython would do
    instead differs per shape (unset attributes, a message kept by
    `BaseException.__new__`) and is left to the reader."""
    base_rec = registry.get_record_for_type(base)
    assert base_rec is not None
    n = base_rec.display_name
    child = child_info.display_name
    if init_method.is_macro_generated:
        head = (f"the '__init__' synthesized by {macro_origin_phrase(init_method)} "
                f"for '{child}' does not call '{n}.__init__'")
    else:
        call = ("'super().__init__(...)'" if single_base
                else f"'{n}.__init__(self, ...)'")
        head = f"'{child}.__init__' does not call {call}"
    msg = f"{head}; TPy default-constructs the '{n}' part instead"
    # A return exception's `Exception` base builds no C++ base, so it has no
    # default constructor to run.
    if registry.is_struct_base(child_info, base_rec):
        fact = cpp_default_init(base)
        if fact is CppDefaultInit.NONE:
            return None
        if fact is CppDefaultInit.USER_INIT:
            owner = registry.init_owner(base_rec)
            if owner is not None and init_is_default_ctor(owner):
                msg += f", which runs '{owner.display_name}.__init__()'"
            else:
                msg += ", which runs an '__init__'"
    if init_method.is_macro_generated:
        msg += "; write an explicit '__init__' that calls it"
    return msg


def skipped_base_inits(registry: 'TypeRegistry', child_info: RecordInfo,
                       init_method: TpyFunction
                       ) -> list[tuple[NominalType, BaseInitDuty]]:
    """The direct bases of `child_info` that its `__init__` (hand-written or
    macro-synthesized) reaches with no parent-initializer call, each with
    what the child owes it (`base_init_duty`, never NONE), in declaration
    order. Each is default-constructed: sema warns or rejects per base,
    codegen value-initializes it."""
    called: IdentitySet[RecordInfo] = IdentitySet()
    for stmt in init_method.body:
        if not is_base_init_call(stmt):
            continue
        assert isinstance(stmt, TpyExprStmt) and isinstance(stmt.expr, TpyMethodCall)
        base = stmt.expr.base_init_direct_base
        rec = registry.get_record_for_type(base) if base is not None else None
        if rec is not None:
            called.add(rec)
    skipped: list[tuple[NominalType, BaseInitDuty]] = []
    for p in child_info.parents:
        duty = registry.base_init_duty(child_info, p)
        if duty is BaseInitDuty.NONE:
            continue
        assert isinstance(p, NominalType)
        rec = registry.get_record_for_type(p)
        if rec is not None and rec not in called:
            skipped.append((p, duty))
    return skipped


def returns_borrow_rooted_at_self(func: 'TpyFunction') -> bool:
    """Whether a method's returned borrow can root at `self`.

    Answers "is what this hands back part of the receiver, or something that
    merely passes through it" -- a `with` manager's `__enter__` returning `self`
    or `self.field` lends out its own storage, while one returning a global
    lends someone else's. Only the second is free to outlive the receiver.

    A root is the one storage root holding the value (`holder_root` under
    `NO_CALLS`): a call's result has none -- a method call's included, which
    may hand back its receiver's storage or an argument's. A return root is
    followed through the body's local bindings, so `tmp = self.item; return
    tmp` reads the same as `return self.item`.

    False needs PROOF, on every return: a root that is external storage (a
    global -- never a local of this body) or a local every one of whose
    bindings is itself external. Everything else keeps the answer True --
    no returns at all, a root that is not a name, a name bound by a form this
    does not model (`written_names` is the chokepoint, so a new binding form
    lands here as unknown rather than as "external"), or a nested def, which
    can rebind an enclosing local out of this walk's sight.
    """
    # name -> the roots its bindings come from; None = unreadable provenance.
    binding_roots: dict[str, list[str | None]] = {}
    return_roots: list[str | None] = []
    saw_return = False
    saw_nested_def = False

    def bind(name: str, source: TpyExpr | None) -> None:
        binding_roots.setdefault(name, []).append(
            holder_root(source, NO_CALLS) if source is not None else None)

    def on_stmt(stmt: TpyStmt) -> None:
        nonlocal saw_return, saw_nested_def
        modeled: set[str] = set()
        if isinstance(stmt, TpyVarDecl):
            bind(stmt.name, stmt.init)
            modeled.add(stmt.name)
        elif isinstance(stmt, TpyForEach):
            bind(stmt.var, stmt.iterable)
            modeled.add(stmt.var)
        elif isinstance(stmt, TpyWith):
            for item in stmt.items:
                if item.target is not None:
                    bind(item.target, item.context_expr)
                    modeled.add(item.target)
        elif isinstance(stmt, TpyNestedDef):
            saw_nested_def = True
        elif isinstance(stmt, TpyReturn):
            saw_return = True
            return_roots.append(
                holder_root(stmt.value, NO_CALLS) if stmt.value is not None
                else None)
        for name in written_names(stmt) - modeled:
            bind(name, None)

    walk_body_stmts(func.body, lambda e: None, on_stmt)
    if not saw_return or saw_nested_def:
        return True

    def is_external(root: str | None, external: set[str]) -> bool:
        return (root is not None and root != "self"
                and (root not in binding_roots or root in external))

    external: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, sources in binding_roots.items():
            if name in external:
                continue
            if all(is_external(src, external) for src in sources):
                external.add(name)
                changed = True

    return not all(is_external(root, external) for root in return_roots)


@dataclass
class LateGroup:
    """What one builder expansion registers after its module's `types` seal
    (`TypeRegistrar.late_group`)."""
    records: list[TpyRecord] = field(default_factory=list)
    infos: list[RecordInfo] = field(default_factory=list)
    functions: list[TpyFunction] = field(default_factory=list)



class TypeRegistrar:
    """Registers builtin types, records, protocols, and functions."""

    def __init__(self, ctx: SemanticContext, type_ops: TypeOperations,
                 protocols: ProtocolChecker, compat: 'TypeCompatibility'):
        self.ctx = ctx
        self.type_ops = type_ops
        self.protocols = protocols
        self.compat = compat
        # Registered signatures whose defaults `resolve_defaults` resolves.
        self._default_sites: list[_DefaultSite] = []
        # The cycle peers the drain ran with, None until it ran.
        self._drained_peers: frozenset[str] | None = None
        # The analyzer's judge of a default (`DefaultJudge`), set by it.
        self.judge: 'DefaultJudge | None' = None
        # Decided at the `expanded` seal; None after (a later registration decides at once).
        self._generator_pending: '_GeneratorPending | None' = _GeneratorPending()

    def _resolve_type_param_bounds(
        self, raw_bounds: dict[str, TpyType], loc,
        type_params: list[str] | None = None, *,
        protocol_only: bool = False,
        enclosing: dict[str, TpyType] | None = None,
    ) -> dict[str, TpyType]:
        """Resolve parsed type parameter bounds, validating each is a
        protocol, a class, or a (sibling/enclosing) type parameter -- a
        protocol only when `protocol_only` (a record's or protocol's bound).

        When `type_params` is supplied (the declaration-order list of param
        names this bounds dict belongs to), bound TypeParamRef references to
        a not-yet-declared sibling are rejected here -- otherwise they slip
        through to `substitute_type_params` at a downstream use site and
        crash with a context-less "Unknown type parameter 'X'". A
        `protocol_only` bound may name its own parameter (`T: Cmp[T]`).
        Each bound's own type arguments are checked in the declaration's
        `declaration_bound_scope` over `enclosing`, its class's bounds.
        """
        def resolve_bound(bound_type: TpyType) -> TpyType:
            resolved_bound = self.type_ops.resolve_type(bound_type)
            if protocol_only:
                if not is_protocol_type(resolved_bound):
                    raise SemanticError(
                        f"Type parameter bound must be a protocol, got {resolved_bound}",
                        loc,
                    )
            elif not _is_valid_type_param_bound(resolved_bound):
                raise SemanticError(
                    f"Type parameter bound must be a protocol, a class, or a "
                    f"type parameter, got {resolved_bound}",
                    loc,
                )
            return resolved_bound

        resolved: dict[str, TpyType] = {}
        if type_params is None:
            for param_name, bound_type in raw_bounds.items():
                resolved[param_name] = resolve_bound(bound_type)
            self._check_bound_spellings(resolved, list(raw_bounds), enclosing, loc)
            return resolved
        # Declaration-order walk so a bound that names a sibling is checked
        # against the params declared so far. raw_bounds only contains bounded
        # params; the iteration drives off `type_params` so unbounded ones
        # still register their declaration position.
        declared_so_far: set[str] = set()
        for param_name in type_params:
            if protocol_only:
                declared_so_far.add(param_name)
            if param_name in raw_bounds:
                resolved_bound = resolve_bound(raw_bounds[param_name])
                self._reject_forward_typeparam_bound_refs(
                    param_name, resolved_bound, type_params, declared_so_far, loc)
                resolved[param_name] = resolved_bound
            declared_so_far.add(param_name)
        self._check_bound_spellings(resolved, type_params, enclosing, loc)
        return resolved

    def _check_bound_spellings(self, resolved: dict[str, TpyType],
                               type_params: list[str],
                               enclosing: dict[str, TpyType] | None,
                               loc) -> None:
        # A bound is never rendered, so the render guard cannot see it.
        scope = declaration_bound_scope(type_params, resolved, enclosing)
        for name, bound in resolved.items():
            resolved[name] = self.type_ops.check_spelled_type(bound, loc, scope)

    def _reject_forward_typeparam_bound_refs(
        self, param_name: str, bound: TpyType,
        type_params: list[str], declared_so_far: set[str], loc,
    ) -> None:
        sibling_set = set(type_params)
        forward = self._first_forward_typeparam_ref(bound, sibling_set, declared_so_far)
        if forward is not None:
            raise SemanticError(
                f"Type parameter '{param_name}' references '{forward}' in its "
                f"bound, but '{forward}' is declared later. Reorder so each "
                f"bound only names previously-declared type parameters.",
                loc,
            )

    def _first_forward_typeparam_ref(
        self, typ: TpyType, sibling_set: set[str], declared_so_far: set[str],
    ) -> str | None:
        if isinstance(typ, TypeParamRef):
            if typ.name in sibling_set and typ.name not in declared_so_far:
                return typ.name
            return None
        for inner in typ.inner_types():
            hit = self._first_forward_typeparam_ref(inner, sibling_set, declared_so_far)
            if hit is not None:
                return hit
        if isinstance(typ, NominalType) and typ.type_args:
            for arg in typ.type_args:
                if isinstance(arg, TpyType):
                    hit = self._first_forward_typeparam_ref(arg, sibling_set, declared_so_far)
                    if hit is not None:
                        return hit
        return None

    def register_tpy_star_import(self) -> None:
        """Register all tpy exports for 'from tpy import *'.

        Registers all exported types and functions from the tpy module
        into the global namespace and imported_names tracking.
        """
        # Register tpy types from type factories (int32, Array, Span, etc.)
        for qname in factory_qnames_in_module("tpy"):
            simple_name = bare_name(qname)
            if simple_name not in self.ctx.imported_names:
                self.ctx.imported_names[simple_name] = ("tpy", simple_name)
                self.ctx.global_ns.bind_imported_name(simple_name, "tpy", simple_name)

        # Register compiled tpy module exports (functions, protocols, type aliases)
        tpy_info = self.ctx.registry.get_module("tpy")
        if tpy_info:
            for name in tpy_info.functions:
                if name not in self.ctx.imported_names:
                    self.ctx.imported_names[name] = ("tpy", name)
                    self.ctx.global_ns.bind_imported_name(name, "tpy", name)
            for name in tpy_info.protocols:
                if name not in self.ctx.imported_names:
                    self.ctx.imported_names[name] = ("tpy", name)
                    self.ctx.global_ns.bind_imported_name(name, "tpy", name)
            if tpy_info.type_aliases:
                for name in tpy_info.type_aliases:
                    if name not in self.ctx.imported_names:
                        self.ctx.imported_names[name] = ("tpy", name)
                        self.ctx.global_ns.bind_imported_name(name, "tpy", name)

    def get_module_function_overloads(self, module_name: str, func_name: str) -> list[FunctionInfo] | None:
        """Look up function overloads in a module using the unified registry."""
        module_info = self.ctx.registry.get_module(module_name)
        if module_info and func_name in module_info.functions:
            return module_info.functions[func_name]
        return None

    def register_enum(self, enum: TpyEnum) -> None:
        """Register an enum type."""
        # Validate no duplicate member names
        seen_names: set[str] = set()
        for name, _, loc in enum.members:
            if name in seen_names:
                raise SemanticError(
                    f"Duplicate enum member name: '{name}'",
                    loc=loc or enum.loc,
                )
            seen_names.add(name)

        # Validate no duplicate values
        seen_values: dict[int, str] = {}
        for name, value, loc in enum.members:
            if value in seen_values:
                raise SemanticError(
                    f"Duplicate enum value {value} "
                    f"(already used by '{seen_values[value]}')",
                    loc=loc or enum.loc,
                )
            seen_values[value] = name

        if (enum.is_int_enum and enum.underlying_type_name
                and enum.underlying_type_name not in INT_ENUM_UNDERLYING_MAP):
            raise SemanticError(
                f"Unknown IntEnum underlying type: '{enum.underlying_type_name}'")
        module_name = self.ctx.module_name if self.ctx.module_name != "__main__" else None
        info = enum_info_of_ast(enum, module_name)
        if enum.is_int_enum and enum.underlying_type_name:
            underlying_tr = int_traits_of(info.underlying_type)
            if underlying_tr is not None:
                for name, value, loc in enum.members:
                    if value < underlying_tr.min_value or value > underlying_tr.max_value:
                        raise SemanticError(
                            f"Enum member '{name}' value {value} is out of range "
                            f"for {info.underlying_type} "
                            f"({underlying_tr.min_value}..{underlying_tr.max_value})",
                            loc=loc or enum.loc,
                        )

        qname = enum_qname(module_name, self.ctx.module_cpp_namespace, enum.name)
        enum_type = NominalType(name=enum.name, type_args=(), _module_qname=qname)
        self.ctx.registry.register_enum(enum_type)
        self.ctx.global_ns.bind_enum(enum_type)
        install_binding(
            self.ctx.module_attributes, enum.name,
            SymbolKind.ENUM, enum_type,
        )
        enum_td = attach_enum_type_def(qname, info)
        # An `@export` enum crosses the CPython boundary as a value (its member's
        # int round-trips through the module's enum type); mark its TypeDef so
        # is_boundary_marshallable admits it as an @export param/return, the same
        # per-type fact exposed classes and scalars use.
        if enum.exposed_to_host:
            enum_td.boundary_marshal = True

    def _check_class_constant_conflicts(
        self, record: TpyRecord, class_constants: dict[str, FieldInfo],
    ) -> None:
        """Reject class-constant names that collide with instance fields,
        methods or nested types on the same class. A shadow of an
        ancestor's constant is checked once every class is registered and
        typed (`check_class_constant_shadows`).

        Runs after `_partition_class_constants` so `record.fields` only holds
        instance fields.
        """
        same_class_names: dict[str, str] = {}
        for fld in record.fields:
            same_class_names[fld.name] = "instance field"
        for method in record.methods:
            same_class_names.setdefault(method.name, "method")
        for nested in record.nested_records:
            same_class_names.setdefault(bare_name(nested.name), "nested record")
        for nested in record.nested_enums:
            same_class_names.setdefault(bare_name(nested.name), "nested enum")
        for cc_name, cc_fld in class_constants.items():
            kind = same_class_names.get(cc_name)
            if kind is not None:
                article = "an" if kind[:1] in "aeiou" else "a"
                raise SemanticError(
                    f"name '{cc_name}' on '{record.name}' is both a class constant "
                    f"and {article} {kind}",
                    loc=cc_fld.loc,
                )

    def check_class_constant_shadows(self, info: RecordInfo) -> None:
        """Validate each class constant of `info` that shadows an
        ancestor's -- every ancestor declaring the name, not just the
        nearest, so a second base cannot hide a first one's `Final`. A
        `Final` blocks the override entirely; a non-final ClassVar permits a
        same-finality, same-type shadow (each class gets its own `static
        inline` slot, matching Python's per-`__dict__` shadowing). Asked
        once both types are settled, so a base declared after the class
        deriving from it gets the same verdict."""
        for parent in self.ctx.registry.iter_ancestor_records(info):
            for cc_name in info.class_constants.keys() & parent.class_constants.keys():
                cc_fld = info.class_constants[cc_name]
                if parent.is_final_class_constant(cc_name):
                    raise SemanticError(
                        f"cannot override Final class constant '{cc_name}' "
                        f"from base '{parent.name}'",
                        loc=cc_fld.loc,
                    )
                if info.is_final_class_constant(cc_name):
                    raise SemanticError(
                        f"cannot redeclare ClassVar '{cc_name}' from base "
                        f"'{parent.name}' as Final; the child's read-only "
                        f"declaration would conflict with the parent's mutable "
                        f"storage",
                        loc=cc_fld.loc,
                    )
                child_type = cc_fld.type
                parent_type = parent.class_constants[cc_name].type
                if child_type != parent_type:
                    raise SemanticError(
                        f"ClassVar '{cc_name}' on '{info.name}' shadows base "
                        f"'{parent.name}.{cc_name}' with incompatible type "
                        f"'{child_type}' (expected '{parent_type}')",
                        loc=cc_fld.loc,
                    )

    def _extract_native_field_rename(self, fld: 'FieldInfo', is_native: bool) -> None:
        """Strip a `native_field("name")` call from `fld.default_expr` and
        record the rename on `fld.native_name`. Caller has already verified
        `fld.default_expr` is a call to `tpy.extern.native_field`
        (`is_native_field_call`).

        Validates that the surrounding class is `@native` and that the call's
        single positional argument is a string literal. Clears `default_expr`
        and `default_value` so downstream validation doesn't treat the call as
        a real initializer.
        """
        call = fld.default_expr
        assert isinstance(call, (TpyCall, TpyMethodCall))
        if not is_native:
            raise SemanticError(
                "native_field() is only allowed on @native classes",
                fld.loc,
            )
        if len(call.args) != 1 or call.kwargs or call.double_star_unpack is not None:
            raise SemanticError(
                "native_field() takes exactly 1 positional string argument",
                fld.loc,
            )
        arg = call.args[0]
        if not isinstance(arg, TpyStrLiteral):
            raise SemanticError(
                "native_field() argument must be a string literal",
                fld.loc,
            )
        fld.native_name = arg.value
        fld.default_expr = None
        fld.default_value = None

    def _first_type_param_in_type(
        self, typ: TpyType, type_params: list[str],
    ) -> str | None:
        """Walk `typ`'s structure and return the first nested `TypeParamRef`
        whose name is in `type_params`, or None. Used by Phase 9 to verify
        that a generic class's class-constant declared type doesn't reference
        any of the class's type parameters.
        """
        if isinstance(typ, TypeParamRef) and typ.name in type_params:
            return typ.name
        for inner in typ.inner_types():
            found = self._first_type_param_in_type(inner, type_params)
            if found is not None:
                return found
        return None

    def _first_type_param_in_expr(
        self, expr: TpyExpr, type_params: list[str],
    ) -> str | None:
        """Return the first `type_params` entry (in declaration order) that
        appears as a `TpyName` anywhere in `expr`, or None. Used by Phase 9
        to verify that the initializer of a class constant on a generic
        class doesn't reference any of the class's type parameters
        (e.g. `Final[int32] = T()`). Iterating `type_params` rather than the
        set intersection keeps the error message deterministic across runs.
        """
        names = collect_name_refs(expr)
        return next((p for p in type_params if p in names), None)

    def _partition_class_constants(
        self, record: TpyRecord,
    ) -> tuple[dict[str, FieldInfo], dict[str, bool], set[str]]:
        """Split class-body Final/ClassVar annotations off `record.fields` into
        a class_constants dict (PEP 591 implicit-`ClassVar` rule for
        `Final[T] = value`; PEP 526 `ClassVar[T] = value` for mutable
        class-scoped storage).

        Mutates `record.fields` in place to drop routed entries so the rest of
        register_record (and downstream sema/codegen) only sees instance fields.
        Returns (class_constants, finality, in_class_var) -- the second dict
        maps each entry's name to True (Final, read-only, `static constexpr`)
        or False (mutable ClassVar, `static inline`); the set names the
        entries the source wrapped in `ClassVar`.
        """
        is_native = record.linkage != RecordLinkage.DEFAULT
        is_native_c = record.linkage == RecordLinkage.NATIVE_C
        is_generic = bool(record.type_params)

        class_constants: dict[str, FieldInfo] = {}
        finality: dict[str, bool] = {}
        in_class_var: set[str] = set()
        remaining: list[FieldInfo] = []
        partitioned_any = False
        for fld in record.fields:
            unwrapped = try_unwrap_class_constant(fld.type)
            if unwrapped is None:
                remaining.append(fld)
                continue
            inner_wrap, is_final, wrapped_in_class_var = unwrapped
            partitioned_any = True

            if is_generic:
                # Phase 9: T-independent class constants on generic classes
                # are supported -- the inner type and initializer must not
                # reference any of the class's type parameters. T-dependent
                # forms (`Final[T]`, `Final[int32] = T()`) are deferred to
                # a future extension because they need per-monomorphization
                # codegen. The initializer check is name-based (collides
                # with type-param-shadowed globals): in C++ the template
                # parameter shadows the surrounding namespace inside the
                # template body, so a generic class's constant initializer
                # that *names* a type-param would emit invalid C++ even if
                # TPy's sema would resolve it to a module global.
                bad_param = self._first_type_param_in_type(inner_wrap, record.type_params)
                if bad_param is not None:
                    raise SemanticError(
                        f"class constant '{fld.name}' on generic class "
                        f"'{record.name}' references type parameter "
                        f"'{bad_param}' in its declared type; only "
                        f"T-independent class constants are supported",
                        loc=fld.loc,
                    )
                if fld.default_expr is not None:
                    bad_name = self._first_type_param_in_expr(fld.default_expr, record.type_params)
                    if bad_name is not None:
                        raise SemanticError(
                            f"class constant '{fld.name}' on generic class "
                            f"'{record.name}' references type parameter "
                            f"'{bad_name}' in its initializer; only "
                            f"T-independent class constants are supported",
                            loc=fld.loc,
                        )
            if is_native_c:
                raise SemanticError(
                    "`@native_c` classes have no static members; "
                    "declare a free `native_global` instead",
                    loc=fld.loc,
                )
            # Phase 10: `Final[T] = native_field("rename")` on @native class
            # constants -- treat as an extern binding (no TPy-side initializer)
            # with a per-symbol rename. Mirrors the instance-field native_field
            # handling at the top of register_record, but partitioning runs first
            # so we extract here for class constants. ClassVar on @native is
            # rejected below before this matters.
            if is_final and is_native_field_call(fld.default_expr):
                self._extract_native_field_rename(fld, is_native)
            if is_native:
                if not is_final:
                    raise SemanticError(
                        "ClassVar on @native classes is not supported; "
                        "TPy-owned mutable storage conflicts with C++-owned extern binding. "
                        "Use module-level `native_global` for a mutable extern static",
                        loc=fld.loc,
                    )
                if fld.default_expr is not None:
                    raise SemanticError(
                        "Final initializer conflicts with C++-owned storage; "
                        "use `Final[T]` without value to bind to an extern static, "
                        "or remove `@native` if you want TPy to own the constant",
                        loc=fld.loc,
                    )
                if contains_hole(inner_wrap):
                    raise SemanticError(
                        hole_needs_value_message(
                            "a constant of a @native class"),
                        loc=fld.loc)
            else:
                if fld.default_expr is None:
                    if is_final:
                        raise SemanticError(
                            "Final[T] without an initializer in a class body is not yet supported; "
                            "use `Final[T] = value` for a class constant",
                            loc=fld.loc,
                        )
                    raise SemanticError(
                        "ClassVar without an initializer is not supported; "
                        "use `ClassVar[T] = value`",
                        loc=fld.loc,
                    )
            # A spelled type is settled here, before the class's own
            # registration reads it (a field default naming the constant);
            # one the value fills is settled once the constants step fills it
            # (`StatementAnalyzer.type_constant`).
            written = inner_wrap
            if not contains_hole(inner_wrap):
                inner_wrap = constant_storage_type(
                    self.ctx, inner_wrap, is_final, fld.loc)
            if fld.name in class_constants:
                raise SemanticError(
                    f"Duplicate class constant '{fld.name}' in '{record.name}'",
                    loc=fld.loc,
                )
            class_constants[fld.name] = FieldInfo(
                name=fld.name,
                type=inner_wrap,
                default_value=fld.default_value,
                default_expr=fld.default_expr,
                is_factory_default=fld.is_factory_default,
                loc=fld.loc,
                native_name=fld.native_name,
            )
            if not contains_hole(written):
                publish_written_type(self.ctx, class_constants[fld.name],
                                     written)
            finality[fld.name] = is_final
            if wrapped_in_class_var:
                in_class_var.add(fld.name)
        if partitioned_any:
            record.fields[:] = remaining
        return class_constants, finality, in_class_var

    def _generator_yield_type(self, func: TpyFunction, kind: str,
                              loc: 'SourceLocation | None' = None,
                              resolved_return: TpyType | None = None
                              ) -> TpyType:
        """The yield type generator `func`'s `Iterator[T]` return declares
        (a `kind` of "method" or "function"); any other return is
        rejected. Body analysis of its `yield`s reads it."""
        loc = loc or func.loc
        if resolved_return is None:
            resolved_return = self.type_ops.resolve_type(func.return_type)
        if not admits_generator_return(resolved_return):
            raise SemanticError(
                f"Generator {kind} must have return type 'Iterator[T]', "
                f"got '{resolved_return}'",
                loc,
            )
        if not resolved_return.type_args:
            raise SemanticError(
                f"Iterator must have a type argument, e.g. Iterator[int32]",
                loc,
            )
        yield_type = resolved_return.type_args[0]
        self._check_yield_copyable_after_types(yield_type, loc)
        return yield_type

    def _check_yield_copyable_after_types(self, yield_type: TpyType, loc) -> None:
        # Reads the yield type's nocopy, solved at the module's `types` seal.
        self.ctx.after_types(
            lambda: self._validate_generator_yield_copyable(yield_type, loc))

    def _validate_generator_yield_copyable(self, yield_type: TpyType, loc) -> None:
        """Reject a generator whose VALUE-slot yield would copy a non-copyable value.

        Only a VALUE-ABI element is stored by value and handed out as a copy by
        `__next__()` -- there a `@nocopy` / `__del__` element would hit a deleted
        copy constructor. Under BORROW_REF the slot is `val_or_ref<T>` (a borrow,
        no copy) and under OWNED the slot moves out, so a non-copyable element is
        fine for both -- the per-yield rooting check in `_analyze_yield` enforces
        those instead. This is the declaration-driven yield-ABI rule (the element
        type drives the slot form, mirroring function returns)."""
        # Only a non-Own value-type element copies into the slot; an Own[T] yield
        # moves and a non-value yield borrows, so neither needs a copy ctor.
        if (isinstance(unwrap_readonly(unwrap_ref_type(yield_type)), OwnType)
                or not yield_type.is_value_type()):
            return
        if not self.ctx.is_type_non_copyable(yield_type):
            return
        reason = (self.ctx.nocopy_reason(yield_type)
                  if self.ctx.is_type_nocopy(yield_type)
                  else f"non-copyable type '{yield_type}'")
        raise SemanticError(
            f"Generator cannot yield {reason}: each yielded value is stored by "
            f"value and handed out as a copy by __next__(), which requires a "
            f"copy constructor. Yield a copyable type, or a tuple whose "
            f"elements are yielded by reference.",
            loc,
        )

    def _reject_interior_field_markers(self, record: TpyRecord) -> None:
        """Reject `unsafe_interior_mutable[...]` field annotations.

        On a `Ptr` field the marker is redundant -- readonly never reaches
        through a pointer -- and the name is reserved for an inline field that
        stays mutable through a readonly owner, which does not exist yet.
        """
        for fld in record.fields:
            if not isinstance(fld.type, InteriorMutableType):
                continue
            inner = fld.type.wrapped
            if isinstance(unwrap_readonly(inner), PtrType):
                raise SemanticError(
                    f"unsafe_interior_mutable[...] on field '{fld.name}' is no "
                    f"longer needed: readonly does not reach through a Ptr, so "
                    f"declare the field as '{inner}'",
                    loc=fld.loc,
                )
            raise SemanticError(
                f"unsafe_interior_mutable[...] on field '{fld.name}' is not "
                f"supported: the marker is reserved for an inline field that "
                f"stays mutable through a readonly owner, which is not "
                f"implemented yet",
                loc=fld.loc,
            )

    def _fill_field_holes(self, fld: FieldInfo, record: TpyRecord) -> None:
        """Fill each `_` of instance field `fld`'s annotation, as written,
        from the type its default has as far as the early typer names it
        (`field_hole_type`): `n: _ = 5` is `n: int32 = 5`. Any other
        default is refused, also where an alias drops every `_`
        (`First[int32, _]`), so the field's default is the same whatever
        its holes' fate. The analyzer judges the default at the filled type
        with every other default."""
        default = fld.default_expr
        assert default is not None, "a field without a default refuses '_'"
        # A member default (`C.LIMIT`, `Color.RED`) is typed through what
        # it names, stamped here; its check against the filled type runs
        # with the other defaults'.
        check_type_member_default(self.ctx, default, None, fld.loc,
                                  target_noun="field",
                                  scope_record=record.name)
        value_type = field_hole_type(self.ctx, default, record.name)
        if (isinstance(default, TpyFieldAccess)
                and default.class_constant_owner is not None
                and value_type is not None):
            # A hole stands for the type as the source spells it: a class
            # constant's declaration's, not its storage (`Final[str]` is a
            # `str`).
            cc = default.class_constant_owner.class_constants[default.field]
            if not contains_hole(cc.type):
                value_type = cc.written_type
        if (isinstance(default, TpyName) and value_type is not None):
            head = default_scope_name(self.ctx, default.name, record.name,
                                      default, fld.loc)
            assert head.holder is not None
            cc = head.holder.class_constants[default.name]
            if (not contains_hole(cc.type)
                    and is_published(cc, FieldInfo.written_type)):
                value_type = cc.written_type
        if value_type is None:
            # An imported helper that is no class (a macro's `field(...)`)
            # says why.
            imported = (default.resolved_import
                        if isinstance(default, (TpyCall, TpyMethodCall))
                        else None)
            if (imported is not None and self.ctx.macro_registry is not None
                    and self.ctx.macro_registry.get_export(*imported)
                    is not None):
                raise SemanticError(
                    f"field '{fld.name}' takes its type from its default, "
                    f"and a {imported[1]}(...) default does not give it one "
                    f"yet; write the type", fld.loc)
            if isinstance(default, TpyNoneLiteral):
                raise self.ctx.undeduced_hole_error(
                    fld.type, default, fld.loc,
                    spelled=record.written_annotations[fld.name].ref.loc)
            # A default no field takes is refused as the written type's
            # would be, so writing the type is not a step toward a second
            # refusal.
            prefilter(default, "field")
            if _calls_code(self.ctx, default, record.name):
                raise non_constant_field_default_error(record, default.loc)
            raise SemanticError(
                f"field '{fld.name}' takes its type from its default; write "
                f"the type", fld.loc)
        if not contains_hole(fld.type):
            # An alias dropped every `_`.
            return
        if contains_hole(value_type):
            assert isinstance(default, (TpyFieldAccess, TpyName))
            spelled = (default.name if isinstance(default, TpyName)
                       else '.'.join((*(name_path(default.obj) or ()),
                                      default.field)))
            raise SemanticError(
                f"field '{fld.name}' takes its type from its default "
                f"'{spelled}', a class constant whose type is deduced from "
                f"its value too; write the type of one of them", fld.loc)
        # A default is a literal or a constant the class reads, judged as
        # a local's value is: a whole `_` keeps a constant's view
        # (`v: _ = Source.V` is a `StrView`, as `v: StrView = Source.V`
        # is), while `_ | None` owns it, as `str | None` does. The
        # default's own check types it only later.
        filled = self.type_ops.fill_type_holes(
            fld.type, value_type, record.written_annotations[fld.name],
            warn_node=default, at=fld.loc, value=default,
            leaf_value_type=value_type)
        if filled is None:
            raise self.ctx.undeduced_hole_error(fld.type, default, fld.loc)
        fld.type = filled

    def _validate_instance_field(
        self, fld: FieldInfo, record: TpyRecord, is_generic: bool,
    ) -> None:
        """Validate one instance field's type and persist its resolved form.

        Shared by `register_record` (declared fields) and the subclass
        `__init__`-field inference of the shape step (`infer_init_fields`,
        fields added after that pass), so inferred fields get the same INT-type-param
        / redundant-Own / protocol / Self / Fn rejections and the resolve_type
        write-back rather than slipping through to ill-formed C++.
        """
        # Check INT type params before general validation (to provide field location)
        if isinstance(fld.type, TypeParamRef) and fld.type.kind == TypeParamKind.INT:
            raise int_type_param_as_type_error(fld.type.name, fld.loc)
        # A field owns its value inline regardless, so Own on a field is
        # redundant -- including `Optional[Own[T]]`, since a field
        # `Optional[T]` is `std::optional<T>` either way (the borrow default
        # that makes the exemption load-bearing exists only for locals).
        if type_contains_own(fld.type,
                             allow_optional_own=False):
            raise SemanticError(
                f"Own[T] is redundant in this field type ('{fld.type}'): a "
                f"field owns its value inline -- remove the Own.",
                loc=fld.loc
            )
        # Hashable-conformance check is deferred to the second-pass
        # validate_record_field_protocols: records defined later in the
        # same module aren't fully registered yet (no methods), so a
        # field `dict[KeyDefinedLater, V]` would false-reject here.
        fld.type = self.type_ops.validate_type(
            fld.type, allow_type_param_ref=is_generic, loc=fld.loc,
            check_hashable_constraints=False,
            bound_scope=declaration_bound_scope(record.type_params,
                                                record.type_param_bounds),
        )
        # Persist the resolved type back so downstream sema/codegen sees
        # parser-level NominalType placeholders substituted with registered
        # enums / protocol-flagged types / resolved aliases.
        resolved_fld_type = self.type_ops.resolve_type(fld.type)
        fld.type = resolved_fld_type
        # Protocol types cannot be used as field types
        if is_protocol_type(resolved_fld_type):
            raise SemanticError(
                f"Protocol type '{fld.type}' cannot be used as a field type in '{record.name}'. "
                f"Protocols are only valid as function and method parameters",
                loc=fld.loc
            )
        # Self cannot be used as a field type (infinite size or broken codegen)
        if _contains_self_type(fld.type):
            raise SemanticError(
                f"Self cannot be used as a field type in '{record.name}'",
                loc=fld.loc
            )
        if contains_fn_type(fld.type):
            raise SemanticError(
                "Fn type is only valid in parameter position. "
                "Use Callable for fields, returns, and locals",
                loc=fld.loc
            )

    def register_record(self, record: TpyRecord) -> None:
        """Register a record type. One registered after its module's
        `types` seal joins the open builder expansion's group
        (`late_group`), solved with the group's other records when the
        expansion ends."""
        if not self.ctx.types_sealed:
            self._register_record(record)
            return
        group = self.ctx.late_group
        if group is None:
            raise FactInvariantError(
                f"record '{record.name}' registered after the 'types' seal "
                f"of '{self.ctx.module_name}' outside a builder expansion")
        self._register_record(record)
        info = self.ctx.registry.get_record(record.name)
        assert info is not None and not is_published(info, RecordInfo.is_nocopy), record.name
        group.records.append(record)
        group.infos.append(info)

    @contextmanager
    def late_group(self) -> 'Iterator[LateGroup]':
        """The records and functions one builder expansion registers after
        the module's `types` seal, as one group: inside, the expansion's
        own trait window is open and the checks that read traits queue;
        when it ends, the group's macro-emitted names are promoted, its
        records solved together (so a record may hold one emitted after
        it), and the queued checks run."""
        assert self.ctx.types_sealed and self.ctx.late_group is None
        group = self.ctx.late_group = LateGroup()
        try:
            name = f"{self.ctx.module_name} (builder expansion)"
            with self.ctx.deferring_trait_checks(name):
                yield group
                promote_macro_types(self.ctx, group.records,
                                    group.functions,
                                    function_signatures=True)
                # Registered after the module's own pass normalized them.
                for func in group.functions:
                    for fi in self.ctx.registry.get_function(func.name) or ():
                        ref_normalize(fi)
                derive_record_traits(
                    group.infos, self.ctx,
                    seal_instance(Seal.TYPES, self.ctx.module_name,
                                  self.ctx.cpp_module_name) + ", late-born",
                    late=True)
        finally:
            self.ctx.late_group = None
        self.ctx.drain_after_types()

    def _register_record(self, record: TpyRecord) -> None:
        is_native = record.linkage != RecordLinkage.DEFAULT
        is_native_c = record.linkage == RecordLinkage.NATIVE_C

        # @virtual_raise promises a hand-written dispatching C++ __raise__,
        # which only an @native class can supply -- plain TPy classes get the
        # auto-emitted `throw *this` override and cannot define their own,
        # so the marker would be accepted-then-meaningless there.
        if record.virtual_raise and record.linkage != RecordLinkage.NATIVE:
            raise SemanticError(
                f"@virtual_raise on '{record.name}' requires @native: it marks "
                f"a hand-written C++ __raise__ as dispatching, and a plain TPy "
                f"class cannot define one",
                record.loc)

        # For generic records, skip validation of TypeParamRef types
        is_generic = bool(record.type_params)

        # For non-@builtin_type user records, pre-register a minimal RecordInfo
        # (name + module + type_params) so that resolve_type's user-record
        # substitution can mint `_module_qname` on references to the class by
        # name inside its own methods/fields (e.g. `def __iter__(self) ->
        # Counter` or `def push(self, x: T) -> Stack[T]`) even while the full
        # info is still being built. type_params is required so validate_type's
        # arity check recognizes `Stack[T]` as a valid generic reference. The
        # full info gets registered below and overwrites this stub.
        # @builtin_type stubs (list, dict, ...) are skipped -- the parser has
        # already registered those.
        #
        # Direct assignment to `registry.records[...]` (not via the
        # `register_record()` method) is intentional: `register_record()` also
        # writes `_qname_index` for `builtin_type_key`-carrying infos, and we
        # don't want the placeholder to pollute that index. The full
        # registration at the bottom of this function goes through the normal
        # path. If `register_record()` grows new side effects, update the
        # comment here so the skip is still audited.
        body_locs = _body_locs(record)
        if not record.builtin_type_key:
            record_module = public_module_name(self.ctx.module_name, self.ctx.module_cpp_namespace) or None
            # If `_pre_populate_decl_exports` minted a skeleton
            # RecordInfo for this record (so cycle peers' bind_imports
            # could find it before our sub-phase 2 ran), adopt that
            # skeleton as the placeholder. The full registration at
            # the bottom mutates the same object so peer registries
            # see the freshly-finalized data.
            placeholder: RecordInfo
            decl_exports = self.ctx.module_decl_exports
            existing_skeleton = (decl_exports.records.get(record.name)
                                 if decl_exports is not None else None)
            if existing_skeleton is not None:
                placeholder = existing_skeleton
                placeholder.module = record_module
                placeholder.defining_module = self.ctx.module_name
                placeholder.type_params = (list(record.type_params)
                                           if record.type_params else [])
                placeholder.type_param_kinds = (list(record.type_param_kinds)
                                                if record.type_param_kinds else [])
            else:
                placeholder = RecordInfo(
                    name=record.name,
                    fields=[],
                    module=record_module,
                    defining_module=self.ctx.module_name,
                    type_params=list(record.type_params) if record.type_params else [],
                    type_param_kinds=list(record.type_param_kinds) if record.type_param_kinds else [],
                )
            # Field defaults are checked against it before the full
            # registration below.
            placeholder.body_locs = body_locs
            self.ctx.registry.records[record.name] = placeholder

        for fld in record.fields:
            # A native field binds a C++ member: no value fills a `_`, even
            # one an alias drops (`First[int32, _]`).
            if (fld.name in record.written_annotations
                    and is_native_field_call(fld.default_expr)):
                raise SemanticError(
                    hole_needs_value_message("a native field"), fld.loc)
        # Partition class-body Final/ClassVar annotations into class_constants
        # (PEP 591 implicit-ClassVar rule for `Final[T] = value`; PEP 526
        # `ClassVar[T] = value` for mutable storage). The remainder of
        # register_record only sees instance fields.
        class_constants, class_constants_finality, in_class_var = (
            self._partition_class_constants(record))

        self._reject_interior_field_markers(record)

        # A field's `_` may take its type from a constant of the class body
        # written before it (`b: _ = K`).
        placeholder_info = self.ctx.registry.records.get(record.name)
        if placeholder_info is not None and not record.builtin_type_key:
            placeholder_info.class_constants = dict(class_constants)
            placeholder_info.class_constants_finality = dict(
                class_constants_finality)
        # A field's `_` is filled from its default before anything reads
        # the field's type (validation, the class macros, the seal).
        for fld in record.fields:
            if fld.name in record.written_annotations:
                self._fill_field_holes(fld, record)

        # Resolve record-level type param bounds first: every type spelled in
        # the record is checked in them.
        if record.type_param_bounds:
            record.type_param_bounds.update(self._resolve_type_param_bounds(
                record.type_param_bounds, record.loc,
                type_params=list(record.type_params), protocol_only=True))

        # Validate field types
        for fld in record.fields:
            self._validate_instance_field(fld, record, is_generic)

        # Macro phase: apply class macros (@dataclass, @model, ...)
        # then resolve any TypeRefNodes in macro-added method bodies.
        # See `sema/macros.py` for why this runs inside sema.
        run_macro_phase_for_record(record, self.ctx, [
            ClassConstantView(
                name, None if contains_hole(cc.type) else cc.type,
                class_constants_finality[name], name in in_class_var, cc.loc)
            for name, cc in class_constants.items()])

        # The method set is final here (written + class-macro-added).
        self._check_class_constant_conflicts(record, class_constants)
        # __await__ on user types: rejected as "not yet supported" per
        # docs/ASYNC_DESIGN.md's v1 sema exclusions. v3+ may support
        # user-defined __await__ adaptation for CPython interop.
        for m in record.methods:
            if m.name == "__await__":
                raise SemanticError(
                    f"user-defined '__await__' is not yet supported "
                    f"(method on '{record.display_name}'); v1 only supports the "
                    f"structural Awaitable protocol via `poll(self, "
                    f"waker: Waker) -> Own[Poll[T]]`",
                    m.loc or record.loc,
                )

        del_method = record.del_method
        if del_method:
            if del_method.params:
                raise SemanticError(
                    f"'__del__' must not have parameters",
                    del_method.loc or record.loc,
                )
            if not isinstance(del_method.return_type, VoidType):
                raise SemanticError(
                    f"'__del__' must return None, got '{del_method.return_type}'",
                    del_method.loc or record.loc,
                )
            if del_method.is_staticmethod:
                raise SemanticError(
                    f"'__del__' cannot be a static method",
                    del_method.loc or record.loc,
                )
            if del_method.type_params:
                raise SemanticError(
                    f"'__del__' cannot have type parameters",
                    del_method.loc or record.loc,
                )
        move_method = record.move_method
        if move_method:
            # Codegen inlines __move__ into the move ctor and marks the source
            # moved-from via the __tpy_owned_ drop flag, which only exists for
            # classes with __del__; without it the body would be silently
            # dropped (default member-wise move used instead).
            if del_method is None:
                raise SemanticError(
                    f"'__move__' requires the class to define '__del__' "
                    f"(the relocating move pairs with custom destruction)",
                    move_method.loc or record.loc,
                )
            if len(move_method.params) != 1 or not isinstance(
                    move_method.params[0][1], OwnType):
                raise SemanticError(
                    f"'__move__' must take exactly one 'Own[Self]' parameter "
                    f"(the move source)",
                    move_method.loc or record.loc,
                )
            if not isinstance(move_method.return_type, VoidType):
                raise SemanticError(
                    f"'__move__' must return None, got "
                    f"'{move_method.return_type}'",
                    move_method.loc or record.loc,
                )
            if move_method.is_staticmethod:
                raise SemanticError(
                    f"'__move__' cannot be a static method",
                    move_method.loc or record.loc,
                )

        # A macro-installed method is admitted as one (`admit_macro_methods`).
        assert not any(m.is_nested_def for m in record.methods), (
            f"a method of '{record.name}' is still a nested def")
        self._refuse_constructor_set(record)
        # Each `typing.overload` set becomes its copies, before expansion,
        # so a copy expands as a written `@dispatch` variant does.
        record.methods = self.copy_overload_sets(record.methods, record)
        # Expand methods on the final method set (source + macro-added).
        # Runs self-flag derivation, validation, @auto_readonly / property
        # setter wrapping, and cloning.  Idempotent on already-expanded
        # clones, so running once per record here is safe.
        implicit_pairs = expand_methods_for_record(record)

        # Check for duplicate method definitions (second definition silently wins in Python,
        # but it is always a bug and can interfere with @override checks).
        # Runs post-expansion so the clone flags correctly exempt clone
        # pairs. @overload stubs are exempt -- multiple stubs + one
        # implementation share the same name. Property getter+setter share
        # a name -- also exempt.
        propagate_clone_names: set[str] = {m.name for m in record.methods if not m.is_written_def}
        overload_names: set[str] = {m.name for m in record.methods if m.is_overload_stub}
        property_method_names: set[str] = {m.name for m in record.methods if m.is_property_getter or m.is_property_setter}
        seen_method_names: set[str] = set()
        for method in record.methods:
            if method.name in overload_names or method.name in propagate_clone_names:
                continue
            if method.name in property_method_names:
                continue
            if method.name in seen_method_names:
                raise SemanticError(
                    f"Method '{method.name}' defined twice in class '{record.display_name}'",
                    method.loc or record.loc,
                )
            seen_method_names.add(method.name)
        seen_nested: set[str] = set()
        for nested in sorted([*record.nested_records, *record.nested_enums],
                             key=lambda n: (n.loc.line, n.loc.column) if n.loc else (0, 0)):
            if nested.name in seen_nested:
                raise SemanticError(
                    f"Class '{nested.name.rpartition('.')[2]}' defined twice in "
                    f"class '{record.display_name}'", nested.loc or record.loc)
            seen_nested.add(nested.name)


        # Extract native_field() renames on @native classes. The call is not a
        # real default -- it's stripped here so the const validation below
        # doesn't see it. Class-constant fields are handled separately in
        # `_partition_class_constants` (which runs earlier, before macros).
        for fld in record.fields:
            if not is_native_field_call(fld.default_expr):
                continue
            self._extract_native_field_rename(fld, is_native)

        init_params = []
        if record.init_method:
            init_defaults = record.init_method.defaults
            for i, (pname, ptype) in enumerate(record.init_method.params):
                has_default = bool(init_defaults) and i < len(init_defaults) and init_defaults[i] is not None
                resolved_ptype = self.type_ops.resolve_type(ptype, protocols_only=True)
                init_params.append((pname, resolved_ptype, init_defaults[i] if has_default else None))
        elif is_native and record.fields:
            # Native records without __init__: synthesize init_params from fields.
            for fld in record.fields:
                init_params.append((fld.name, fld.type, fld.default_expr))
        elif record.is_typed_dict and record.fields:
            # total=False: wrap all field types in Optional, set None as default
            if record.is_total_false:
                for fld in record.fields:
                    if not isinstance(fld.type, OptionalType):
                        fld.type = OptionalType(fld.type)
                    if fld.default_expr is None:
                        fld.default_expr = own_default(
                            TpyNoneLiteral(loc=fld.loc))
            # Synthesize init_params from fields (all keyword-constructible).
            # total=True: all required (no defaults). total=False: Optional with None default.
            for fld in record.fields:
                default = fld.default_expr if record.is_total_false else None
                init_params.append((fld.name, fld.type, default))
        # Each field default is judged where the class body writes it
        # (after the macros transformed it), before any `__init__` reading
        # it as its parameter default.
        field_slots = [(fld.name, fld.type, fld.default_expr)
                       for fld in record.fields
                       if fld.default_expr is not None]
        if field_slots:
            self._queue_default_site(_DefaultSite(
                field_slots, record.name, members_typed=True, noun="field",
                record=record))
        field_ctor = (FunctionInfo(
            name=record.name,
            params=[ParamInfo(name, ptype, default_expr=default)
                    for name, ptype, default in init_params],
            return_type=VOID, is_method=True,
            # A native record's C++ declares its own member initializers,
            # not the TPy defaults: every call passes them.
            _emits_cpp_defaults=not is_native)
            if record.init_method is None and init_params else None)

        # Build the Self type for this record (used to substitute SelfType in methods)
        record_self_type = receiver_self_type(record, self.ctx.registry)

        # Pre-compute ids of mutable clones from @auto_readonly (flagged by the parser).
        # Used below to prevent implicit_readonly from clobbering declared_readonly=False on these
        # methods, which would break mutable-vs-const overload tie-breaking.
        mutable_clone_ids: set[int] = {id(m) for m in record.methods
                                       if not m.is_written_def}


        # Register all methods
        methods = {}
        # Parallel map of method-name -> source nodes, in registration order.
        # Used by `_reject_same_param_overloads` to anchor diagnostics at the
        # offending method's location.
        method_nodes: dict[str, list] = {}
        # Compute the record's qname once so method FunctionInfos can carry it
        # (enables qname-based identification at codegen, e.g. peephole folds).
        if record.builtin_type_key:
            owning_type_qname = record.builtin_type_key
        else:
            _mod = public_module_name(self.ctx.module_name, self.ctx.module_cpp_namespace) or self.ctx.module_name
            owning_type_qname = f"{_mod}.{record.name}"
        for method in record.methods:
            method_has_type_params = bool(method.type_params)
            allow_tpref = is_generic or method_has_type_params
            if (method.name in OPERATOR_DUNDERS
                    and not is_binding(method)
                    and any(tp not in (record.type_params or ())
                            for tp in method.type_params)):
                raise SemanticError(
                    f"operator method '{method.name}' cannot have its own type "
                    f"parameters yet; give the parameter a concrete type or make "
                    f"the class generic",
                    method.loc or record.loc,
                )

            # Validate Self usage: not allowed in @staticmethod. A @classmethod
            # is exempt -- `cls` binds it to the defining record, which the
            # substitution below resolves.
            if method.is_staticmethod and not method.is_classmethod:
                for pname, ptype in method.params:
                    if _contains_self_type(ptype):
                        raise SemanticError(
                            f"Self type cannot be used in @staticmethod '{record.display_name}.{method.name}' "
                            f"parameter '{pname}'",
                            method.loc or record.loc,
                        )
                if _contains_self_type(method.return_type):
                    raise SemanticError(
                        f"Self type cannot be used as return type of "
                        f"@staticmethod '{record.display_name}.{method.name}'",
                        method.loc or record.loc,
                    )
            # Substitute Self -> record type and resolve cross-module protocol flags
            method_params = [
                (n, self.type_ops.resolve_type(
                    self.type_ops.substitute_self(t, record_self_type), protocols_only=True))
                for n, t in method.params
            ]
            method_return = self.type_ops.resolve_type(
                self.type_ops.substitute_self(method.return_type, record_self_type), protocols_only=True)
            method_type_param_bounds = self._resolve_type_param_bounds(
                method.type_param_bounds, method.loc or record.loc,
                type_params=list(method.type_params),
                enclosing=record.type_param_bounds)
            if method_type_param_bounds:
                method.type_param_bounds.update(method_type_param_bounds)
            scope = declaration_bound_scope(method.type_params,
                                            method.type_param_bounds,
                                            record.type_param_bounds)

            formed_params = []
            for pname, ptype in method_params:
                if has_auto_readonly(ptype):
                    raise SemanticError(
                        f"Internal error: unresolved 'auto_readonly[T]' in parameter "
                        f"'{pname}' of '{record.display_name}.{method.name}'",
                        method.loc or record.loc,
                    )
                if not contains_type_param(ptype):
                    # Hashable check deferred (see field-validation comment
                    # above): sibling records aren't fully registered yet.
                    ptype = self.type_ops.validate_type(
                        ptype, allow_type_param_ref=allow_tpref,
                        loc=method.loc or record.loc,
                        check_hashable_constraints=False,
                    )
                else:
                    ptype = self.type_ops.check_spelled_type(
                        ptype, method.loc or record.loc, scope)
                formed_params.append((pname, ptype))
            method_params = formed_params
            if not contains_type_param(method_return):
                method_return = self.type_ops.validate_type(
                    method_return, allow_type_param_ref=allow_tpref,
                    loc=method.loc or record.loc,
                    check_hashable_constraints=False,
                )
            else:
                method_return = self.type_ops.check_spelled_type(
                    method_return, method.loc or record.loc, scope)
            # Protocol types cannot be used as method return types.
            # Exceptions: @dynamic protocols, and bindings (C++ handles the
            # actual return type).
            if is_protocol_type(method_return):
                pi = protocol_info_of(method_return)
                is_native_stub = is_binding(method)
                # __iter__ returns Iterator[T] which is a protocol -- allow it since
                # C++ codegen uses auto return type (deduced from body).
                is_iter_method = iterator_return_needs_no_yield(
                    method, in_record=True) and (
                    is_iterator_protocol(method_return)
                    or (isinstance(method_return, NominalType)
                        and method_return.qualified_name() == qnames.ITERABLE))
                message = None
                if not (pi and pi.is_dynamic) and not is_native_stub and not is_iter_method:
                    message = (
                        f"Protocol type '{method_return.name}' cannot be used as a return type in '{record.display_name}.{method.name}'. "
                        f"Only @dynamic protocols can be used as return types")
                    if not has_body(method):
                        raise SemanticError(message, method.loc or record.loc)
                if has_body(method) and (message is not None
                                         or is_iterator_protocol(method_return)):
                    # Refused unless a generator's (its own refusal then):
                    # whether the body yields is decided on the expanded
                    # body.
                    self._hold_protocol_return(method, method_return, message,
                                               method.loc or record.loc)
            # For the mutable clone of a auto_readonly pair, skip implicit_readonly so
            # that the mutable clone keeps declared_readonly=False. This allows tie-breaking in
            # method resolution to correctly distinguish the two clones based on receiver
            # const-ness. Without this, implicitly-readonly methods like __span__ would have
            # both clones marked declared_readonly=True, making tie-breaking pick the wrong clone.
            is_mutable_propagate_clone = id(method) in mutable_clone_ids
            is_implicit_readonly = (
                method.name in IMPLICIT_READONLY_METHODS
                and not method.readonly_opt_out
                and not is_mutable_propagate_clone
            )
            # @pure implies readonly, but never for the mutable clone of an
            # auto_readonly pair -- the clone hands out a mutable borrow, so
            # its receiver must stay non-const (same reason as the
            # implicit_readonly exemption).
            frozen_readonly = (record.is_frozen and method.name != "__init__"
                               and not method.readonly_opt_out
                               and not is_mutable_propagate_clone)
            pure_readonly = method.is_pure and not is_mutable_propagate_clone
            resolved_readonly = (method.declared_readonly or frozen_readonly
                                 or is_implicit_readonly or pure_readonly)
            # An implicit pair's readonly half is readonly as the clone,
            # spelled only when the user wrote the pair as well.
            spelled = (method.declared_readonly and not method.readonly_self
                       and implicit_pairs.get(method, True))
            causes = frozenset(cause for cause, holds in (
                (ReadonlyCause.FROZEN, frozen_readonly),
                (ReadonlyCause.DUNDER, is_implicit_readonly),
                (ReadonlyCause.PURE, pure_readonly),
                (ReadonlyCause.SPELLED, spelled),
                (ReadonlyCause.SELF, method.readonly_self),
                (ReadonlyCause.PAIR, method in implicit_pairs)) if holds)
            # A readonly the user did not spell (an implicitly-readonly
            # dunder, `@pure`, a frozen record) declares what the result
            # borrows readonly with it -- in the declared type, which every
            # reader of the result takes its access from. An explicit
            # `@readonly` leaves the return type as written.
            implicit_result: ReadonlyCause | None = None
            # An iterator is a value the receiver lends nothing to readonly
            # through, a generator's frame or not.
            if (resolved_readonly and not method.declared_readonly
                    and not is_iterator_protocol(method_return)
                    and not method.is_staticmethod and not method.is_classmethod
                    # `copy()` hands out what `__copy__` returns: a fresh
                    # object however its type is spelled.
                    and method.name != COPY_HOOK):
                implied = readonly_result(method_return)
                if not isinstance(unwrap_ref_type(implied), OwnType):
                    implicit_result = strongest_readonly_cause(
                        causes, READONLY_RESULT_CAUSE_RANK)
                method_return = implied
            method.declared_readonly = resolved_readonly
            method.emits_const = resolved_readonly
            method_defaults = method.defaults if method.defaults else []
            # Propagate resolved types back to AST so analyzer/codegen see concrete types.
            # Attach class-level type param bounds to TypeParamRef instances so that
            # codegen can check bounds (e.g. T: ValueType) without context lookup.
            class_bounds = _unshadowed_bounds(record.type_param_bounds,
                                              method.type_params,
                                              method.type_param_bounds)
            if class_bounds:
                method_params = [
                    (n, attach_type_param_bounds(t, class_bounds))
                    for n, t in method_params
                ]
                method_return = attach_type_param_bounds(method_return, class_bounds)
            # Validate that auto_readonly[T] in return type is only on @auto_readonly methods.
            # With parser cloning, clones always have auto_readonly=False and their return types
            # already have AutoReadonlyType resolved. If a user writes auto_readonly[T]
            # without the decorator, it's an error.
            if has_auto_readonly(method_return):
                raise SemanticError(
                    f"'auto_readonly[T]' in return type is only allowed on "
                    f"@auto_readonly methods ('{record.display_name}.{method.name}')",
                    method.loc or record.loc,
                )
            if has_auto_own(method_return):
                raise SemanticError(
                    f"'auto_own[T]' in return type is only allowed on "
                    f"auto_own[Self] methods ('{record.display_name}.{method.name}')",
                    method.loc or record.loc,
                )
            method.params = method_params
            method.return_type = method_return
            method.omitted_params = tuple(
                (n, self.type_ops.substitute_self(t, record_self_type), d)
                for n, t, d in method.omitted_params)
            # Inplace dunders must return self (the record type), not None or Own[T]
            if method.name in CONST_PARAMS_METHODS:
                if isinstance(method_return, OwnType):
                    raise SemanticError(
                        f"'{method.name}' must return self ('{record.display_name}'), "
                        f"not Own[{method_return.wrapped}] -- inplace methods return self, not a new value",
                        method.loc or record.loc,
                    )
                if isinstance(method_return, VoidType):
                    raise SemanticError(
                        f"'{method.name}' must return self ('{record.display_name}'), not None",
                        method.loc or record.loc,
                    )
                if not same_base_type(method_return, record_self_type):
                    raise SemanticError(
                        f"'{method.name}' must return self ('{record.display_name}'), "
                        f"got '{method_return}'",
                        method.loc or record.loc,
                    )
            kw_start = method.keyword_only_start
            method_param_infos = [
                ParamInfo(n, t,
                          default_expr=method_defaults[i] if i < len(method_defaults) else None,
                          keyword_only=(kw_start is not None and i >= kw_start),
                          positional_only=i < method.num_posonly_params)
                for i, (n, t) in enumerate(method_params)
            ]
            # *args goes before keyword-only params so call-site arg packing
            # (`_analyze_and_pack_varargs`) sees the canonical
            # [fixed..., variadic, kwonly...] layout shared with free functions.
            if method.vararg_name is not None and method.vararg_type is not None:
                # A variadic coroutine factory's await-call lowering is not
                # wired and miscompiles to opaque C++; reject at the source.
                if method.is_async:
                    raise SemanticError(
                        "Variadic positional parameters (*args) are not yet "
                        "supported on async methods",
                        method.loc or record.loc
                    )
                va_type = self.type_ops.check_spelled_type(
                    self.type_ops.resolve_type(method.vararg_type),
                    method.loc or record.loc, scope)
                method.vararg_type = va_type
                va_param = ParamInfo(method.vararg_name, _vararg_span_type(va_type),
                                     is_variadic=True)
                if kw_start is not None and kw_start < len(method_param_infos):
                    method_param_infos.insert(kw_start, va_param)
                else:
                    method_param_infos.append(va_param)
            if method.kwarg_name is not None and method.kwarg_type is not None:
                resolved_kwarg_type = self.type_ops.check_spelled_type(
                    self.type_ops.resolve_type(method.kwarg_type),
                    method.loc or record.loc, scope)
                method_param_infos.append(ParamInfo(method.kwarg_name, resolved_kwarg_type,
                                                    is_kwargs=True))
            # async def method: callers see Cancellable[T]. Mirrors free async def
            # (line ~2603); the user's T stays on method.return_type for codegen
            # and the body-return checker. Cancellable structurally extends
            # Awaitable, so `await` / `async for` / `async with` still match.
            if method.is_async:
                fi_method_return = make_cancellable(
                    NONE if isinstance(method_return, VoidType) else method_return)
            else:
                fi_method_return = method_return
            if (method.name in DUNDER_CPP_TEMPLATES and method.native_name
                    and not method.native_function):
                # The operator reaches the method, so a rename would be
                # silently ignored.
                raise SemanticError(
                    f"@native(\"{method.native_name}\") cannot rename operator "
                    f"method '{method.name}': the operator calls it; bind it "
                    f"undecorated or with a bare @native",
                    method.loc or record.loc)
            shared_spelling = (DUNDER_CPP_TEMPLATES.get(method.name)
                               if not (method.cpp_template or method.native_function)
                               else None)
            native_mutates, element_effect = self._declared_arg_effects(
                method, method_param_infos)
            # Methods built by the IR lowering or a macro reach here without
            # the parser, so the implicit error return is applied here, and
            # the parser's async refusal repeated for them.
            declared_error_return = (method.error_return
                                     or implicit_error_return(method.name))
            if method.is_async and declared_error_return:
                raise SemanticError(async_error_return_refusal(
                    method.name, record.display_name, declared_error_return,
                    explicit=method.error_return is not None),
                    method.loc or record.loc)
            func_info = FunctionInfo(
                name=method.name,
                body=method,
                params=method_param_infos,
                return_type=fi_method_return,
                async_inner_return=method_return if method.is_async else None,
                declared_readonly=resolved_readonly,
                readonly_causes=causes,
                auto_readonly_params_resolved=method.auto_readonly_params_resolved,
                is_pure=method.is_pure,
                hidden_from_operators=method.hidden_from_operators,
                is_transient=method.is_transient,
                checks_signals=method.checks_signals,
                is_consuming=method.is_consuming,
                is_method=True,
                is_async=method.is_async,
                send_override=method.send_override,
                sync_override=method.sync_override,
                is_staticmethod=method.is_staticmethod,
                is_classmethod=method.is_classmethod,
                is_property_getter=method.is_property_getter,
                is_property_setter=method.is_property_setter,
                property_name=method.property_name,
                _linkage=method.linkage,
                decorated_linkage=method.decorated_linkage,
                _native_name=method.native_name,
                _native_function=method.native_function,
                native_mutates=native_mutates,
                native_element_effect=element_effect,
                element_access=method.element_access,
                native_cpp_return_type=method.native_cpp_return_type,
                cpp_template=method.cpp_template or shared_spelling,
                _compiler_spelling=shared_spelling is not None,
                _emits_cpp_defaults=emits_cpp_defaults(method),
                type_params=list(method.type_params),
                type_param_bounds=method_type_param_bounds,
                error_return_type=(qualify_exception_name(declared_error_return,
                                                          self.ctx.registry,
                                                          self.ctx.module_name)
                                   if declared_error_return else None),
                kwarg_name=method.kwarg_name,
                owning_type_qname=owning_type_qname,
                is_auto_readonly_mutable_clone=method.is_auto_readonly_mutable_clone,
                originating_module=self.ctx.module_name,
                variant_decl=method,
            )
            self._defer_param_defaults(func_info, record)
            func_info.following_components = method.following_components
            func_info.implicit_readonly_result = implicit_result
            compiler = get_current_compiler()
            if compiler is not None and not method.is_stub:
                compiler.method_bodies.setdefault(
                    (owning_type_qname, method.name), []).append(method)
            contract = self._resolve_result_contract(method, func_info)
            if contract is not None and contract.declares_borrow:
                # What the stub declares replaces the signature inference.
                self._stamp_declared_borrow(func_info, contract)
            elif lends_by_signature(func_info):
                # Body-less stubs get no body-derived borrow facts: the
                # lifetime checks read what their signature lets the result
                # point into (`stub_result_lenders`, open type parameters
                # holding anything until a call instantiates them). Its
                # ACCESS is the signature's, as for the TPy twin: an accessor
                # whose result follows the receiver spells `@auto_readonly`.
                func_info.return_borrows_from = stub_result_lenders(
                    func_info, self.ctx.registry)
            # Propagate qualified name back to AST so codegen can use it directly.
            # ReturnException validation is deferred to validate_method_error_returns()
            # because the ReturnException marker on exception records is set by
            # the shape step (`classify_throwable`), which runs after register_record.
            if func_info.error_return_type:
                method.error_return = func_info.error_return_type
            if method.is_property_getter or method.is_property_setter:
                # Property getter/setter share a name -- store both in the list
                methods.setdefault(method.name, []).append(func_info)
                method_nodes.setdefault(method.name, []).append(method)
            elif method.is_overload_stub:
                # Accumulate overload stubs for this method name
                methods.setdefault(method.name, []).append(func_info)
                method_nodes.setdefault(method.name, []).append(method)
            elif (method.name in methods
                  and any(m.declared_readonly != func_info.declared_readonly
                          or m.is_consuming != func_info.is_consuming
                          for m in methods[method.name])):
                # auto_readonly or auto_own clone: add the complementary overload
                methods[method.name].append(func_info)
                method_nodes[method.name].append(method)
            else:
                methods[method.name] = [func_info]
                method_nodes[method.name] = [method]

        self._validate_method_overload_groups(record)
        self._validate_element_access(record, methods, method_nodes)

        # Per-method same-param-diff-return check. Mirrors the free-function
        # check in register_overload_group, with the auto_readonly /
        # auto_own const-qualified variants exempted (they emit as
        # `&` / `const &` / `&&` qualified C++ overloads and are not
        # ambiguous). Property getter/setter pairs are excluded too --
        # they're a pair, not alternative overloads, and codegen emits
        # them under the property's distinct lvalue/rvalue paths.
        # Dynamic-attr dunders are excluded so their own
        # `_validate_dyn_dunder_kind` can produce a more specific
        # diagnostic ("__getattr__ cannot be @overload" / "@dispatch").
        for method_name, method_infos in methods.items():
            if len(method_infos) <= 1:
                continue
            if method_name in _DYN_ATTR_DUNDERS:
                continue
            if any(fi.is_property_getter or fi.is_property_setter for fi in method_infos):
                continue
            self._reject_same_param_overloads(
                method_infos, method_nodes.get(method_name), is_method=True)

        # Auto-synthesize __iter__() -> Self on iterator types (has __next__ but no __iter__)
        if "__next__" in methods and "__iter__" not in methods:
            methods["__iter__"] = [FunctionInfo(
                name="__iter__",
                params=[],
                return_type=record_self_type,
                is_method=True,
                declared_readonly=False,
                owning_type_qname=owning_type_qname,
            )]

        # Attach resolved bounds to TypeParamRef instances in RecordInfo method
        # signatures so downstream code (codegen, type_ops) can check bounds.
        if record.type_param_bounds:
            for method_list in methods.values():
                for i, func_info in enumerate(method_list):
                    class_bounds = _unshadowed_bounds(
                        record.type_param_bounds, func_info.type_params,
                        func_info.type_param_bounds)
                    new_params = [
                        dc_replace(p, type=attach_type_param_bounds(p.type, class_bounds))
                        for p in func_info.params
                    ]
                    new_return = attach_type_param_bounds(func_info.return_type, class_bounds)
                    if (any(np.type is not op.type for np, op in zip(new_params, func_info.params))
                            or new_return is not func_info.return_type):
                        method_list[i] = dc_replace(
                            func_info, params=new_params, return_type=new_return)

        # Validate __copy__ signature
        has_copy = record.copy_method is not None
        if has_copy:
            copy_loc = record.copy_method.loc
            if record.is_nocopy:
                raise SemanticError(
                    f"@nocopy class '{record.name}' cannot define __copy__",
                    record.loc,
                )
            copy_info = methods["__copy__"][0]
            if len(copy_info.params) > 0:
                raise SemanticError(
                    f"__copy__ must take no parameters (besides self)",
                    copy_loc,
                )
            ret = copy_info.return_type
            inner = ret.wrapped if isinstance(ret, OwnType) else ret
            # The instantiation too: a copy of `Box[T]` is a `Box[T]`.
            if not same_base_type(inner, record_self_type):
                raise SemanticError(
                    f"__copy__ must return {record_self_type}, got {ret}",
                    copy_loc,
                )

        # Validate __exit__ signature (v1.5 M1). Parser already enforces the
        # 3-param shape; sema checks return + param types.
        #   - return type: `bool` (may suppress) or `None` (cleanup-only).
        #   - exc_type, exc_tb: `None` (carry no payload in v1.5).
        #   - exc_val: `None` (cleanup-only) or `Optional[BaseException]`
        #     (synthesized default for unannotated; lets the body inspect).
        # Other shapes are rejected so the codegen call-site doesn't need
        # to handle exotic param types.
        # A `with` / `async with` makes one exit call for every way out of
        # the block, while CPython picks the variant from the exception the
        # block raised (or None): a set's variant would be chosen once for
        # every path. Lifting this needs a variant per exit path
        # (BUGS.md#aexit-lacks-exit-checks).
        # A set counts the variants a call chooses among: the stubs of an
        # implementation (or the `@dispatch` defs), else the one def.
        for exit_name in ("__exit__", "__aexit__"):
            written = [m for m in record.methods
                       if m.name == exit_name and m.is_written_def]
            variants = [m for m in written if m.is_overload_stub] or written
            if len(variants) > 1:
                raise SemanticError(
                    f"{exit_name} cannot be overloaded",
                    next((m.loc for m in record.methods
                          if m.name == exit_name), record.loc),
                )
        if "__exit__" in methods:
            exit_loc = next(
                (m.loc for m in record.methods if m.name == "__exit__"),
                record.loc,
            )
            exit_info = methods["__exit__"][0]
            # Canonical-signature hint appended to every __exit__
            # validation error so the user sees the complete expected
            # shape in one diagnostic instead of fixing slots in
            # round-trips. Return alternatives are spelled `-> bool`
            # vs `-> None` (not `bool | None`) since the user picks
            # one shape; the `exc_val: None` opt-out is noted briefly.
            exit_hint = (
                " (expected `def __exit__(self, exc_type: None, "
                "exc_val: BaseException | None, exc_tb: None) -> bool` "
                "for suppressing managers, or `-> None` for cleanup-only; "
                "`exc_val: None` is also accepted to opt out of inspection)"
            )
            ret = exit_info.return_type
            if ret != BOOL and not is_void_like_type(ret):
                raise SemanticError(
                    f"__exit__ must return bool or None, got {ret}{exit_hint}",
                    exit_loc,
                )
            if len(exit_info.params) == 3:
                # exc_type (idx 0) and exc_tb (idx 2): must be None.
                for slot_name, slot_idx in (("exc_type", 0), ("exc_tb", 2)):
                    pt = exit_info.declared_param(slot_idx).core
                    if not is_void_like_type(pt):
                        raise SemanticError(
                            f"__exit__ {slot_name} must be None, got "
                            f"{exit_info.params[slot_idx].type}{exit_hint}",
                            exit_loc,
                        )
                # exc_val (idx 1): None (no inspection) or
                # Optional[BaseException] (the builtin). Use registry
                # lookup rather than name compare so a user class named
                # `BaseException` (different qname / different record)
                # doesn't satisfy this.
                exc_val_t = exit_info.declared_param(1).core
                base_exc_record = self.ctx.registry.find_record_by_qname(
                    qnames.BASE_EXCEPTION)
                ok = exc_val_t == NONE
                if (not ok and isinstance(exc_val_t, OptionalType)
                        and isinstance(exc_val_t.inner, NominalType)
                        and base_exc_record is not None):
                    inner_record = self.ctx.registry.get_record_for_type(
                        exc_val_t.inner)
                    ok = inner_record is base_exc_record
                if not ok:
                    raise SemanticError(
                        f"__exit__ exc_val must be None or "
                        f"Optional[BaseException], got "
                        f"{exit_info.params[1].type}{exit_hint}",
                        exit_loc,
                    )

        # Validate __getattr__ signature (D16 / dynamic attributes Phase 1).
        # Full rejection rules (decorators, async, generators, etc.) come in
        # Phase 4; Phase 1 enforces the load-bearing shape: param count, name
        # type, and return-type allow-list.
        if "__getattr__" in methods:
            ga_loc = _validate_dyn_dunder_kind(record, "__getattr__")
            ga_info = methods["__getattr__"][0]
            if len(methods["__getattr__"]) > 1:
                raise SemanticError(
                    "__getattr__ cannot be overloaded",
                    ga_loc,
                )
            if len(ga_info.params) != 1:
                raise SemanticError(
                    f"__getattr__ must take exactly one parameter besides self (the attribute name)",
                    ga_loc,
                )
            name_param = ga_info.params[0]
            if not is_str_type(ga_info.declared_param(0).core):
                raise SemanticError(
                    f"__getattr__ name parameter must be 'str', got {name_param.type}",
                    ga_loc,
                )
            ret = ga_info.return_type
            if ret is None or not _is_valid_dyn_getattr_return(ret):
                raise SemanticError(
                    f"__getattr__ return type must be a value type, Any, or Own[T]; "
                    f"got {ret} (bare reference / view types are not allowed)",
                    ga_loc,
                )

        # Validate __setattr__ signature (D16 Phase 2). Same baseline shape
        # as __getattr__: exact param count, str name, no overloads. Value
        # type V is unrestricted (any TPy type). Return must be None.
        if "__setattr__" in methods:
            sa_loc = _validate_dyn_dunder_kind(record, "__setattr__")
            sa_info = methods["__setattr__"][0]
            if len(methods["__setattr__"]) > 1:
                raise SemanticError(
                    "__setattr__ cannot be overloaded",
                    sa_loc,
                )
            if len(sa_info.params) != 2:
                raise SemanticError(
                    "__setattr__ must take exactly two parameters besides self "
                    "(the attribute name and the value)",
                    sa_loc,
                )
            sa_name_param = sa_info.params[0]
            if not is_str_type(sa_info.declared_param(0).core):
                raise SemanticError(
                    f"__setattr__ name parameter must be 'str', got {sa_name_param.type}",
                    sa_loc,
                )
            sa_ret = sa_info.return_type
            if not isinstance(sa_ret, VoidType):
                raise SemanticError(
                    f"__setattr__ must return None, got {sa_ret}",
                    sa_loc,
                )

        # Validate __delattr__ signature (D16 Phase 3). Mirrors __setattr__
        # without the value param.
        if "__delattr__" in methods:
            da_loc = _validate_dyn_dunder_kind(record, "__delattr__")
            da_info = methods["__delattr__"][0]
            if len(methods["__delattr__"]) > 1:
                raise SemanticError(
                    "__delattr__ cannot be overloaded",
                    da_loc,
                )
            if len(da_info.params) != 1:
                raise SemanticError(
                    "__delattr__ must take exactly one parameter besides self "
                    "(the attribute name)",
                    da_loc,
                )
            da_name_param = da_info.params[0]
            if not is_str_type(da_info.declared_param(0).core):
                raise SemanticError(
                    f"__delattr__ name parameter must be 'str', got {da_name_param.type}",
                    da_loc,
                )
            da_ret = da_info.return_type
            if not isinstance(da_ret, VoidType):
                raise SemanticError(
                    f"__delattr__ must return None, got {da_ret}",
                    da_loc,
                )

        # Build property registry from @property getter/setter methods
        properties: dict[str, PropertyInfo] = {}
        field_names = {f.name for f in record.fields}
        for method_name, overloads in list(methods.items()):
            for fi in overloads:
                if fi.is_property_getter:
                    if method_name in field_names:
                        raise SemanticError(
                            f"Property '{method_name}' conflicts with field of the same name",
                            record.loc,
                        )
                    # Both clones of a parser-cloned getter are accessors; the
                    # first is the getter calls bind (`PropertyInfo.getter`).
                    if method_name not in properties:
                        properties[method_name] = PropertyInfo(name=method_name)
                    properties[method_name].accessors.append(fi)
                elif fi.is_property_setter:
                    setter_target = fi.property_name
                    if setter_target and setter_target in properties:
                        if properties[setter_target].setter is not None:
                            raise SemanticError(
                                f"Property '{setter_target}' already has a setter defined",
                                record.loc,
                            )
                        properties[setter_target].accessors.append(fi)
                    else:
                        raise SemanticError(
                            f"@property setter '{method_name}' has no matching @property getter",
                            record.loc,
                        )
        # Validate setter name doesn't conflict with existing methods
        for prop_name, prop_info in properties.items():
            if prop_info.setter is not None:
                setter_cpp_name = f"set_{prop_name}"
                if setter_cpp_name in methods:
                    raise SemanticError(
                        f"Property setter 'set_{prop_name}' conflicts with method '{setter_cpp_name}'",
                        record.loc,
                    )
        # Remove property methods from methods dict (not callable as
        # obj.method()). Pruning the redundant mutable getter clone for
        # value-typed returns happens later, in prune_value_property_clones:
        # a user record's is_value_type flag is only set during the protocol
        # pass, so checking it here misclassifies value-record returns and
        # leaves both clones alive (identical const C++ signatures ->
        # redefinition error).
        for prop_name in properties:
            methods.pop(prop_name, None)

        # Set provisional parent from bases (for get_all_fields during macro execution).
        # Full classification (protocols, circular check) is deferred to the
        # shape step (`classify_record_bases`, `check_circular_inheritance`).
        provisional_parent = None
        for base in record.bases:
            if isinstance(base, NominalType) and self.ctx.registry.get_record_for_type(base) is not None:
                provisional_parent = base
                break

        for method_infos in methods.values():
            mark_overload_group(method_infos)
        info = RecordInfo(
            name=record.name,
            fields=record.fields,
            has_init=record.init_method is not None or record.is_typed_dict,
            init_params=init_params,
            field_ctor=field_ctor,
            methods=methods,
            properties=properties,
            class_constants=class_constants,
            class_constants_finality=class_constants_finality,
            type_params=record.type_params,
            type_param_kinds=record.type_param_kinds,
            type_param_bounds=record.type_param_bounds,
            parents=[provisional_parent] if provisional_parent is not None else [],
            implemented_protocols=[],
            # @native records always carry a C++ name (defaulting to the
            # class's Python name when the user didn't provide a rename via
            # `@native("Foo")`). Forcing the leading `::` via ensure_qualified
            # keeps every reference unambiguously global, even when generated
            # code lives inside `namespace tpyapp::<module>`. Nested @native
            # records (parser-allowed but unused in the corpus) keep
            # native_name=None and fall through to the dotted-name registration
            # path in codegen_cpp/generator.py.
            native_name=(
                ensure_qualified(record.native_name) if record.native_name
                else (ensure_qualified(record.name)
                      if is_native and "." not in record.name else None)
            ),
            is_native=is_native,
            is_native_c=is_native_c,
            is_indirecting=record.is_indirecting,
            owns_elements=record.owns_elements,
            is_borrowing_view=record.is_borrowing_view,
            iter_yields_ref_tuple_proxies=record.iter_yields_ref_tuple_proxies,
            declared_nocopy=record.is_nocopy,
            send_override=record.send_override,
            sync_override=record.sync_override,
            send_override_when=record.send_override_when,
            sync_override_when=record.sync_override_when,
            move_override=record.move_override,
            match_args=record.macro_match_args,
            is_frozen=record.is_frozen,
            is_typed_dict=record.is_typed_dict,
            is_total_false=record.is_total_false,
            has_del=record.del_method is not None,
            has_copy=has_copy,
            has_move=record.move_method is not None,
            builtin_type_key=record.builtin_type_key,
            virtual_raise=record.virtual_raise,
            module=public_module_name(self.ctx.module_name, self.ctx.module_cpp_namespace) or None,
            defining_module=self.ctx.module_name,
            exposed_to_host=record.exposed_to_host,
            enum_companion_of=record.enum_companion_of,
            body_locs=body_locs,
        )
        # Adopt the pre-populated skeleton when available so peer
        # registries that captured a reference during bind_imports
        # see the freshly-finalized fields without a separate resync.
        decl_exports = self.ctx.module_decl_exports
        if decl_exports is not None and not record.builtin_type_key:
            existing_skeleton = decl_exports.records.get(record.name)
            if existing_skeleton is not None:
                info = _adopt_skeleton(existing_skeleton, info)
        self.ctx.registry.register_record(info)
        if record.enum_companion_of is not None:
            # Reached only through its enum: no name binding and no module
            # attribute, so Python code cannot spell it, and an importer of
            # the enum reaches it through the shared EnumInfo.
            td = type_def_of(receiver_self_type(record, self.ctx.registry))
            assert td is not None and td.enum is not None
            td.enum = dc_replace(td.enum, companion=info)
        else:
            self.ctx.global_ns.bind_record(info)
        # Per-module attribute table (Phase 1). Local definition: no
        # defining_module override, so binding is "owned by this module".
        # Skips builtin records (int32, list, ...) -- those are
        # attached to TypeDef and don't surface as module attributes.
        if not record.builtin_type_key and record.enum_companion_of is None:
            install_binding(
                self.ctx.module_attributes, record.name,
                SymbolKind.RECORD, info,
            )
        # Attach RecordInfo to the TypeDef registry under a stable qname:
        # - @builtin_type stubs (list, dict, Array, ...) attach onto the
        #   pre-existing static TypeDef by its builtin_type_key; the static
        #   entry keeps its category (LIST/ARRAY/...) and picks up the
        #   stub-contributed methods/fields.
        # - User records use `{module}.{name}`; entry-point records fall
        #   back to `__main__.{name}`. Mirrors the enum treatment so every
        #   record has a queryable TypeDef entry.
        # @builtin_type-with-body records (Task, future siblings) with no
        # pre-existing static TypeDef rely on the auto-derived is_send /
        # is_sync below: a field-walk diagnoses non-Send fields (e.g. Rc).
        # If a refactor strips such a field, is_send/is_sync silently flip
        # to True. Watch for that on field-shape changes to these records.
        if info.builtin_type_key:
            attach_dynamic_type_def(
                info.builtin_type_key,
                TypeCategory.RECORD,
                record=info,
            )
        else:
            record_td = attach_dynamic_type_def(
                info.qualified_name(),
                TypeCategory.RECORD,
                record=info,
            )
            # An @export class crosses the CPython boundary as its own
            # PyType_FromSpec type; mark its TypeDef so is_boundary_marshallable
            # admits it through the same per-type fact the scalars use.
            if info.exposed_to_host:
                record_td.boundary_marshal = True
        # Local class definition shadows any `from X import name` import:
        # if registry.functions still holds an entry under this name
        # (left over from an earlier function-import), clear it so the
        # class binding wins lookups. The attribute-table cell was
        # re-bound to RECORD by `install_binding` above.
        self.ctx.registry.functions.pop(info.name, None)

        # Warn when a field or method name shadows an auto-synthesized C++ method
        SYNTHESIZED_FROM_DUNDER = {
            "size": "__len__",
            "begin": "__span__",
            "end": "__span__",
        }
        field_names = {f.name for f in record.fields}
        method_names = {m.name for m in record.methods}
        user_names = field_names | method_names
        for synth_name, dunder in SYNTHESIZED_FROM_DUNDER.items():
            if synth_name in user_names and dunder in methods:
                self.ctx.warning_from_loc(
                    f"'{synth_name}' shadows auto-generated C++ {synth_name}() "
                    f"from {dunder}; consider renaming",
                    record.loc,
                )

        # C++ lookup cannot disambiguate a member and a nested type sharing
        # a name inside the same struct: `Outer::Foo::A` would resolve to
        # the member, not the enum, and `EnumUtil<Outer::Foo>` fails to
        # compile. No local rename rescues this; reject the collision.
        # Nested names are the dotted form (set by Parser._prefix_nested_names),
        # so strip the prefix for the short-name comparison.
        nested_type_names = {
            bare_name(nr.name) for nr in record.nested_records
        }
        nested_type_names.update(
            bare_name(ne.name) for ne in record.nested_enums
        )
        collisions = nested_type_names & user_names
        if collisions:
            collide = sorted(collisions)[0]
            raise SemanticError(
                f"Class '{record.name}' declares both a nested type '{collide}' "
                f"and a field/method '{collide}'; the generated C++ would be "
                f"ambiguous -- rename one of them",
                record.loc,
            )

    def classify_record_bases(self, record: TpyRecord) -> None:
        """Shape step, first pass: classify a record's bases into parent
        classes and implemented protocols, and set the facts its own bases
        decide (the ValueType flag).

        Called after all records AND protocols are registered to allow forward
        references, for every record of the module before any later step.

        Supports inheritance from:
        - User-defined classes (NominalType with is_record)
        - Builtin types (ArrayType, etc.)
        - Protocols (NominalType with is_protocol)
        """
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None:
            return

        # Native records can only inherit from other native records or protocols.
        # (the C++ inheritance already exists, we just track it for type checking)
        if record_info.is_native and record.bases:
            for base in record.bases:
                if isinstance(base, NominalType):
                    # Protocols are fine (express interface conformance, not C++ inheritance)
                    if self.ctx.registry.protocol_for_type(base) is not None:
                        continue
                    base_record = self.ctx.registry.get_record_for_type(base)
                    if not base_record or not base_record.is_native:
                        raise SemanticError(
                            f"@{record.linkage.value} class '{record.name}' can only inherit from other @native classes",
                            record.loc
                        )

        # Classify bases into class-parents vs protocol implementations.
        # We do this here (not in register_record) so forward-referenced protocols are recognized.
        parents_collected: list[TpyType] = []
        implemented_protocols: list[NominalType] = []

        for base_type in record.bases:
            # Check if this base is actually a protocol (handles forward references)
            base_proto = self.ctx.registry.protocol_for_type(base_type)

            if base_proto is not None:
                # It's a protocol implementation - set the is_protocol flag correctly
                protocol_type = base_type.with_protocol_flag(True)
                # Set _module_qname from the protocol's registry entry so that
                # qualified_name() returns the correct module (not just the
                # _protocol_modules fallback which is first-write-wins)
                if not protocol_type._module_qname and base_proto.module:
                    # Use public module name for qualified_name() comparisons
                    pub_module = public_module_name(base_proto.module)
                    protocol_type = NominalType(
                        protocol_type.name, protocol_type.type_args, True,
                        f"{pub_module}.{protocol_type.name}",
                        protocol_type.is_dynamic_protocol)
                implemented_protocols.append(protocol_type)
            elif isinstance(base_type, NominalType) and base_type.is_record:
                # Check if parent is generic and requires type args
                parent_info = self.ctx.registry.get_record_for_type(base_type)
                if parent_info is None:
                    raise SemanticError(
                        f"Parent class '{base_type.name}' not defined for '{record.name}'",
                        record.loc
                    )
                if parent_info.is_generic() and not base_type.type_args:
                    raise SemanticError(
                        f"Generic class '{base_type.name}' requires type arguments in '{record.name}'. "
                        f"Use '{base_type.name}[T]' with appropriate type arguments.",
                        record.loc
                    )
                base_type = self.type_ops.validate_record_type_args(
                    base_type, parent_info,
                    allow_type_param_ref=record_info.is_generic(),
                    loc=record.loc)
                # Mint a qname-bearing parent so downstream `is_user_record`
                # (TypeDef-backed) resolves correctly on the stored reference.
                parent = base_type
                if (not base_type._module_qname
                        and not parent_info.builtin_type_key):
                    parent = NominalType(base_type.name, base_type.type_args,
                                         base_type.is_protocol,
                                         parent_info.qualified_name(),
                                         base_type.is_dynamic_protocol)
                parents_collected.append(parent)
            elif self._is_inheritable_builtin(base_type):
                parents_collected.append(base_type)
            else:
                raise SemanticError(
                    f"Invalid base type '{base_type}' in '{record.name}'. "
                    f"Only classes, builtin types, and protocols can be inherited.",
                    record.loc
                )

        # Update RecordInfo with classified bases, bounded where declared so
        # a base's signature substituted at the reference keeps
        # `T: ValueType`, which the one-slot rule reads.
        bounds = record_info.type_param_bounds
        record_info.parents = [attach_type_param_bounds(p, bounds)
                               for p in parents_collected]
        record_info.implemented_protocols = [
            attach_type_param_bounds(p, bounds) for p in implemented_protocols]
        record_info.parents = [self.type_ops.check_spelled_type(b, record.loc)
                               for b in record_info.parents]
        record_info.implemented_protocols = [
            self.type_ops.check_spelled_type(b, record.loc)
            for b in record_info.implemented_protocols]
        # Invalidate the lazy `_is_polymorphic_class` cache: it may have
        # been computed during early validation (register_record's
        # validate_type call) when `implemented_protocols` was empty,
        # cementing a False answer for what's actually a polymorphic
        # class. Now that the protocol list is final, force recomputation
        # on next access.
        record_info._is_polymorphic_class = None

        # Direct C++ inheritance of a generic @dynamic protocol whose methods
        # have TypeParamRef in parameter position would emit overrides spelled
        # with the concrete type where the base virtual is spelled
        # `::tpy::param_val_or_ref_t<T>`, so the override does not bind the
        # virtual slot and the class stays abstract. A SIGNATURE mismatch, so
        # no call-site materialization reaches it. Reject with a clean
        # diagnostic until the override codegen spells the trait; the
        # structural-conformance (adapter) path already does.
        for proto in implemented_protocols:
            if not isinstance(proto, NominalType) or not proto.is_dynamic_protocol:
                continue
            proto_info = self.ctx.registry.protocol_for_type(proto)
            if proto_info is None or not proto_info.type_params:
                continue
            for method_sig in proto_info.methods:
                for pname, ptype in method_sig.params:
                    if contains_type_param(ptype):
                        raise SemanticError(
                            f"Class '{record.name}' cannot directly inherit generic "
                            f"@dynamic protocol '{proto}': method '{method_sig.name}' "
                            f"has type parameter '{ptype}' in parameter position, which "
                            f"the direct-inheritance codegen does not yet support. Use "
                            f"structural conformance instead (remove the explicit base; "
                            f"the adapter path handles parameterized params correctly).",
                            record.loc,
                        )

        # The ValueType marker (field validation deferred to a second pass so
        # that all ValueType records in the module are registered first). An
        # input of the record traits (a readonly view of a value is Sync).
        if any(p.qualified_name() == "tpy.ValueType"
               for p in record_info.implemented_protocols):
            record_info.is_value_type = True

    def check_circular_inheritance(self, record: TpyRecord) -> None:
        """Shape step: reject circular inheritance across any ancestor chain
        once every record's bases are classified, before the walks over
        `parents` and C3 run (C3 would fail as "inconsistent ordering" but
        the message would be less targeted)."""
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None:
            return
        for p in record_info.parents:
            if isinstance(p, NominalType) and p.is_user_record:
                if self._has_circular_inheritance(record_info, p):
                    raise SemanticError(
                        f"Circular inheritance detected: '{record.name}' inherits from '{p.name}'",
                        record.loc
                    )

    def classify_throwable(self, record: TpyRecord) -> None:
        """Shape step: materialize the Throwable-implementer facts on
        RecordInfo (`implements_throwable`, `inherits_base_exception`,
        `is_return_exception`) so codegen (auto-emit) and downstream sema
        sites read one source of truth instead of re-walking the ancestry.
        Before the `__init__`-field inference, whose ancestor filter
        (`is_struct_base`) reads them; the rules are checked in the
        inheritance step (`_check_throwable_conformance`)."""
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None:
            return
        # Single pass over [self, *ancestors] collecting both qname matches.
        implements_throwable = False
        inherits_base_exception = False
        for info in [record_info,
                     *self.ctx.registry.ancestors_before_mro(record_info)]:
            for proto in info.implemented_protocols:
                if isinstance(proto, NominalType) and proto.qualified_name() == qnames.THROWABLE:
                    implements_throwable = True
                    break
            if info is not record_info and info.qualified_name() == qnames.BASE_EXCEPTION:
                inherits_base_exception = True
            if implements_throwable and inherits_base_exception:
                break
        is_return_exception = return_exception_marker(record_info) is not None
        record_info.is_return_exception = is_return_exception
        record_info.inherits_base_exception = inherits_base_exception
        record_info.implements_throwable = (implements_throwable
                                            and not is_return_exception)

    def records_base_first(self, records: Iterable[TpyRecord]) -> list[TpyRecord]:
        """`records` (one module's), each after the bases among them -- the
        order the shape step's field inference and the inheritance step
        walk, so a base defined after its subclass is done first. Source
        order otherwise."""
        by_info: IdentityMap[RecordInfo, TpyRecord] = IdentityMap()
        for record in records:
            info = self.ctx.registry.get_record(record.name)
            if info is not None:
                by_info[info] = record
        done: IdentitySet[RecordInfo] = IdentitySet()
        ordered: list[TpyRecord] = []

        def visit(info: RecordInfo) -> None:
            if info in done:
                return
            done.add(info)
            for anc in self.ctx.registry.ancestors_before_mro(info):
                if anc in by_info:
                    visit(anc)
            ordered.append(by_info[info])
        for info in list(by_info.keys()):
            visit(info)
        return ordered

    def infer_init_fields(self, record: TpyRecord) -> None:
        """Shape step: auto-declare fields from `self.f = param` in this
        record's OWN `__init__`; its bases' first (`records_base_first`).
        Base-less classes are handled at parse time; a class WITH bases
        must wait until here, where its bases are known, so names already
        declared by an ancestor are skipped -- assigning an inherited name
        writes the parent's slot and must NOT be re-declared as a shadow
        field. The names are all it needs, so it runs before the record
        traits are solved, which read the fields it adds.
        Non-default-linkage (@native) records keep their C++-owned fields."""
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None:
            return
        if not (record.bases and record.linkage == RecordLinkage.DEFAULT):
            return
        init_method = record.init_method
        if init_method is None:
            return
        visible = self.ctx.registry.get_all_fields(record_info)
        inferred = auto_declare_fields_from_init(
            init_method, visible, set(record_info.properties.keys()))
        # Inferred fields are added after register_record's field
        # validation, so run the same per-field checks here (the base-less
        # path validates at registration) -- otherwise a
        # protocol/Self/Fn/redundant-Own inferred field slips through to
        # ill-formed C++.
        is_gen = bool(record.type_params)
        for fld in inferred:
            self._validate_instance_field(fld, record, is_gen)
        # record_info.fields IS record.fields (same list), so mutate in place
        # -- both the AST (codegen) and RecordInfo (sema) see it. Own fields
        # take __init__ assignment order (as the parser's base-less path
        # does), so the C++ member-init list, which runs in declaration
        # order, runs in source order.
        record.first_built_field_names, ordered = order_fields_by_init(
            init_method, record.fields + inferred)
        record.fields[:] = ordered

    def check_cleanup_methods(self, record: TpyRecord) -> None:
        """The body scans of `__del__` / `__move__` and the dead Ctrl-C
        handlers, over the composed, expanded methods (`publish_body_facts`)."""
        del_method = record.del_method
        if del_method:
            # A raise that escapes __del__ terminates the process: the body runs
            # in a `noexcept` destructor, so it cannot propagate. Warn rather
            # than reject -- it is valid Python (CPython prints + ignores it),
            # and the with/try fail-fast wrap aborts it anyway if reached. Only
            # an un-try-guarded raise is flagged (one under a `try` may be
            # caught locally); indirect throws need nothrow tracking we lack.
            escaping = _first_escaping_raise(del_method.body)
            if escaping is not None:
                self.ctx.warning(
                    "'raise' in '__del__' cannot propagate: a destructor has no "
                    "caller to receive the exception, so reaching it terminates "
                    "the process -- move the raising code out of '__del__'",
                    escaping,
                )

        move_method = record.move_method
        if move_method:
            # The body is inlined into a noexcept move ctor, so a raise that
            # reaches it std::terminates. A raise lexically under a `try` may
            # be caught locally, so only an un-try-guarded one is rejected;
            # indirect throws (a callee that raises) need nothrow tracking we
            # don't have yet.
            escaping = _first_escaping_raise(move_method.body)
            if escaping is not None:
                raise SemanticError(
                    f"'__move__' must not raise: its body runs inside a "
                    f"'noexcept' move constructor, so a raise terminates the "
                    f"program",
                    escaping.loc or move_method.loc or record.loc,
                )

        # A Ctrl-C defers past __del__ / __move__ / __hash__, so a handler
        # for it written inside one is dead (the sibling of the raise checks
        # above: lexical, over every final body -- a macro can edit one
        # clone; a repeat collapses with the module's duplicate diagnostics).
        for m in record.methods:
            warn_dead_interrupt_handlers(self.ctx, m)


    def validate_record_inheritance(self, record: TpyRecord) -> None:
        """Inheritance step: the rules that need the MRO or the solved
        record traits -- diamond, C3, Throwable, inherited constructor
        parameters, shadowing, overrides, the queued protocol checks,
        movability. Runs for every record after the module's `types` seal,
        so every type substituted here is in its canonical form."""
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None:
            return

        # Reject diamond inheritance with a targeted diagnostic before running C3.
        # Under v1's single-parent gate this is a no-op (detect_diamond early-returns
        # for len(parents) < 2); D22's gate flip automatically activates it.
        diamond = self.ctx.registry.detect_diamond(record_info)
        if diamond is not None:
            anc_name, p1_name, p2_name = diamond
            raise SemanticError(
                f"Diamond inheritance not supported: '{anc_name}' is reachable from "
                f"multiple bases of '{record.name}' (via '{p1_name}' and '{p2_name}'). "
                f"Use @dynamic for runtime polymorphism.",
                record.loc,
            )

        # Compute C3 linearization. Under v1's single-parent invariant this is trivially
        # [parent] + parent.mro_ancestors, but the algorithm runs as-is so D22's multi-base
        # path works without further plumbing. Circular-inheritance was already rejected
        # above, so compute_mro_ancestors cannot recurse infinitely here.
        try:
            record_info.mro_ancestors = self.ctx.registry.compute_mro_ancestors(
                record_info, self._compose_parent_mro)
        except C3LinearizationError as exc:
            raise SemanticError(
                f"Inconsistent base-class ordering in '{record.name}': {exc}",
                record.loc,
            ) from exc
        self._keep_measured_twins(record_info)

        # Throwable conformance rules.
        # (1) Concrete Throwable implementers must inherit builtins.BaseException
        #     (BaseException itself is the only direct Throwable implementer; it
        #     provides the `message` field that codegen's auto-emitted `what()`
        #     reads). (2) Throwable implementers must be copy-constructible at
        #     the C++ level (auto-emitted `clone()` / `__raise__()` do
        #     `make_unique<This>(*this)` / `throw *this`). Both checks are
        #     qname-keyed so user code with a locally-named `Throwable` /
        #     `BaseException` does not collide with the compiler-known rule.
        self._check_throwable_conformance(record, record_info)

        # Mirror Python's MRO-based ctor inheritance: 'class B(A): pass' should
        # accept whatever A() does; mixins (`class C(Base, Mixin): pass`) work
        # the same way when Mixin contributes no __init__.
        # Two+ init-bearing parents stay rejected (silently picking MRO-first
        # is more error-prone than helpful). Generic parents are skipped: their
        # init_params reference unsubstituted type params. @native records are
        # excluded because their C++ struct may not inherit the parent's ctors
        # (e.g. tpy::StopIteration uses `{}`).
        init_parent = self._find_unique_init_parent(record_info)
        if init_parent is not None:
            parent_info = self.ctx.registry.get_record_for_type(init_parent)
            record_info.has_init = True
            record_info.inherits_init_from = init_parent
            # A generic-base instantiation (`Base[14]`) carries the type args,
            # so substitute its params into the inherited init params (the
            # substitution is empty for a non-generic base -- a verbatim copy).
            subst = self.type_ops.build_type_substitution(init_parent)
            record_info.init_params = [
                (name, self.type_ops.substitute_type_params(ptype, subst), default)
                for (name, ptype, default) in parent_info.init_params
            ]

        # Needs MRO, so cannot run earlier.
        self._check_field_shadowing(record, record_info)
        self._check_type_param_member_names(record, record_info)
        self._check_return_exception_fields(record, record_info)

        if len(record_info.parents) >= 2:
            self._check_multi_base_order(record, record_info)
            self._check_multi_base_method_conflicts(record, record_info)
            # Same-name fields across ancestors are legal; ambiguity at
            # `self.x` fires from _try_find_field instead.
            # Every base with __init__ must be invoked explicitly from the
            # child's __init__. Deferred to validate_multi_base_init_calls so
            # the check can inspect the already-analyzed __init__ body.

        # Coordinate method hiding and @override checks.
        # @override methods are handled by _check_override_annotations (which emits a more
        # targeted non-polymorphic warning) and are skipped by _check_method_hiding.
        override_method_names = {m.name for m in record.methods if m.is_override}

        record_info.hides_parent_methods = frozenset(
            m.name for m in record.methods if m.hides_parent)
        # Check for method hiding (child defines method with same name as parent)
        if record_info.parents:
            self._check_method_hiding(record, record_info, override_method_names)

        self._refuse_writing_readonly_dunders(record, record_info)
        self._check_truth_dunder_results(record, record_info)

        # Validate @override annotations (error if no match; warn if non-polymorphic)
        if override_method_names:
            self._check_override_annotations(record, record_info)

        # Validate protocol implementations once the module's records are
        # solved (its `types` seal): a requirement's signature can name a
        # trait (`-> Copyable`) or a record registered after this one. The
        # validations below queue too; queued checks run in the order they
        # were queued, and an immediate registration or declaration error
        # (an override annotation, the bases, inheritance / MRO) may be
        # reported before them.
        for protocol in record_info.implemented_protocols:
            qn = protocol.qualified_name()
            if qn in (qnames.SEND, qnames.SYNC):
                # The marker check names the offending field.
                self.ctx.after_types(
                    lambda qn=qn: self._check_marker(record, record_info, qn))
            else:
                self.ctx.after_types(
                    lambda protocol=protocol: self._check_protocol_conformance(
                        record, record_info, protocol))

        # NativeIterable's C++ concept requires `std::ranges::begin(t)`/`end(t)`,
        # which TPy can only guarantee for built-ins backed by hand-written C++
        # ranges. Use Spannable[T] for span-backed types or Iterable[T] otherwise.
        if not record_info.is_native and any(
                p.qualified_name() == qnames.NATIVE_ITERABLE
                for p in record_info.implemented_protocols):
            def refuse_native_iterable() -> None:
                raise SemanticError(
                    f"Class '{record.name}' cannot implement NativeIterable: "
                    f"NativeIterable is reserved for @native types. "
                    f"Use Spannable[T] for span-backed types, or Iterable[T] "
                    f"for general iteration.",
                    record.loc
                )
            self.ctx.after_types(refuse_native_iterable)

        if record_info.is_value_type:
            self.ctx.after_types(
                lambda: self._check_value_type_claim(record, record_info))

        # A borrow handle is copied like any value; the lifetime checks read
        # the fact only on value types (a reference type is borrow-checked as
        # a reference already).
        if record_info.is_borrowing_view:
            td = get_type_def(record_info.builtin_type_key
                              or record_info.qualified_name())
            if not (record_info.is_value_type
                    or (td is not None and td.is_value_type)):
                def refuse_view() -> None:
                    raise SemanticError(
                        f"Class '{record.name}': @native(borrowing_view=True) "
                        f"requires a value type; declare it with the ValueType "
                        f"marker (class {record.name}(ValueType))",
                        record.loc
                    )
                self.ctx.after_types(refuse_view)

        # The storage members an element-owning type or a view declares are
        # read off its resolved stub once, here, so no consumer walks the
        # record again.
        if record_info.owns_elements or record_info.is_borrowing_view:
            members = _declared_native_members(record_info)
            if record_info.owns_elements:
                self.ctx.after_types(
                    lambda: self._check_element_members(record, record_info, members))
            td = get_type_def(record_info.builtin_type_key
                              or record_info.qualified_name())
            if td is not None:
                latch_native_members(
                    td, members if isinstance(members, NativeMembers) else None)

        # ReturnException marker: register exception type as return-only
        if return_exception_marker(record_info) is not None:
            register_return_exception(record.name)

        # Record-side closure for type_def_registry.is_subtype. Scope is
        # DIRECT implemented protocols + their parent chains; protocols
        # inherited via MRO ancestor records are intentionally NOT
        # included (codegen's is_polymorphic_class_type walks MRO
        # separately for the bases-have-vtable question).
        supertypes: set[str] = set()
        for proto in record_info.implemented_protocols:
            proto_info = protocol_info_of(proto)
            if proto_info is None:
                continue
            supertypes.add(proto_info.qualified_name())
            supertypes.update(proto_info.transitive_supertypes)
        record_info.transitive_supertypes = frozenset(supertypes)

    def fold_movability(self, record: TpyRecord) -> None:
        """Movability: a record is movable iff every field and parent is, OR
        it supplies a relocating move via __move__ (the escape, mirroring how
        __copy__ escapes nocopy). @nomove forces non-movable. Generic records
        re-walk per use-site in NominalType.is_movable; here we fold the
        non-generic answer (and the override/has_move escapes for both).
        One pass in source order, reading the records folded before
        (BUGS.md#nomove-forward-field-relocated)."""
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None:
            return
        is_movable = all(
            f.type.is_movable() or contains_type_kind_param(f.type)
            for f in record_info.fields
        )
        for p in record_info.parents:
            is_movable = is_movable and (p.is_movable() or contains_type_kind_param(p))
        if record_info.has_move:
            is_movable = True
        if record_info.move_override is not None:
            is_movable = record_info.move_override
        record_info.is_movable = is_movable

    def _check_value_type_claim(self, record: TpyRecord,
                                record_info: 'RecordInfo') -> None:
        """A class declaring the ValueType marker defines nothing a copied
        value could not honor."""
        if record_info.declared_nocopy:
            raise SemanticError(
                f"@nocopy class '{record.name}' cannot implement ValueType "
                f"(value types require copy semantics)",
                record.loc
            )
        for hook in ("__copy__", "__move__"):
            method = next((m for m in record.methods
                           if m.name == hook), None)
            if method is not None:
                raise SemanticError(
                    f"ValueType class '{record.name}' cannot define "
                    f"'{hook}': a value is copied implicitly wherever "
                    f"it is passed or bound, so a copy hook would run "
                    f"user code the program never calls; use a "
                    f"regular class",
                    method.loc or record.loc
                )
        if record.del_method is not None:
            raise SemanticError(
                f"ValueType class '{record.name}' cannot define "
                f"'__del__': a value is copied freely, so there is no "
                f"single object to release; use a regular class for a "
                f"type that needs cleanup",
                record.del_method.loc or record.loc
            )

    def _check_element_members(self, record: TpyRecord,
                               record_info: 'RecordInfo',
                               members: NativeMembers | str | None) -> None:
        """@native(elements=True): not a view, and the stub declares its
        element storage."""
        if record_info.is_borrowing_view:
            raise SemanticError(
                f"Class '{record.name}': @native(elements=True) cannot "
                f"be combined with borrowing_view=True: a view owns no "
                f"elements, it borrows its source's",
                record.loc
            )
        if not isinstance(members, NativeMembers):
            raise SemanticError(
                f"Class '{record.name}': @native(elements=True) "
                f"{members or _NO_ELEMENT_MEMBER}",
                record.loc
            )

    def _check_protocol_conformance(self, record: TpyRecord,
                                    record_info: 'RecordInfo',
                                    protocol: NominalType) -> None:
        """A protocol the class declares it implements: every requirement
        holds."""
        protocol_info = protocol_info_of(protocol)
        if protocol_info is None:
            raise SemanticError(
                f"Protocol '{protocol.name}' not defined for implementation in '{record.name}'",
                record.loc
            )

        # Check if record implements all protocol methods.
        # For @builtin_type classes, use the concrete type (e.g. FLOAT32)
        # so Self-substitution in protocol signatures matches method param types.
        record_type: TpyType = NominalType(
            record.name, _module_qname=record_info.qualified_name()
        )
        if record_info.builtin_type_key:
            record_type = builtin_modules.get_builtin_type_obj(record_info.builtin_type_key) or record_type
        if not self.protocols.type_conforms_to_protocol(record_type, protocol):
            # Generate helpful error message describing each conformance issue
            issues = self.protocols.get_protocol_conformance_issues(record_type, protocol)
            if issues:
                detail = "; ".join(issues)
                raise SemanticError(
                    f"Class '{record.name}' does not conform to protocol "
                    f"'{protocol}': {detail}",
                    record.loc
                )
            # Fallback when the detailed scan didn't surface a reason
            # (e.g. marker-protocol / extends gaps checked elsewhere).
            raise SemanticError(
                f"Class '{record.name}' declares implementation of protocol '{protocol}' "
                f"but does not satisfy the protocol requirements",
                record.loc
            )

    def _check_marker(self, record: TpyRecord, record_info: 'RecordInfo',
                      marker: str) -> None:
        """A `Send` / `Sync` marker base, once the traits are solved: an
        override on the same trait refuses before the published answer
        (which folds the override in) is consulted."""
        if marker == qnames.SEND:
            self._check_marker_claim(
                record, record_info, "Send",
                record_info.send_override is None and record_info.is_send,
                record_info.send_override, record_info.send_override_when,
                lambda t: t.is_send() or contains_type_kind_param(t))
        else:
            self._check_marker_claim(
                record, record_info, "Sync",
                record_info.sync_override is None and record_info.is_sync,
                record_info.sync_override, record_info.sync_override_when,
                lambda t: t.is_sync() or contains_type_kind_param(t))

    def _check_marker_claim(
        self, record: TpyRecord, record_info: 'RecordInfo', trait: str,
        structural_ok: bool, override: 'bool | None',
        override_when: 'tuple[str, ...] | None', field_ok,
    ) -> None:
        """Validate a `class Foo(Send)` / `class Foo(Sync)` opt-in marker:
        the structural derivation must agree (the claim is checked, not
        trusted), and trait-override decorators on the same record are
        rejected (redundant for @unsafe_*, contradictory for @no*, conflicting
        for a conditional @unsafe_* with if_params_* kwargs)."""
        unsafe_dec = f"@unsafe_{trait.lower()}"
        opt_out_dec = f"@no{trait.lower()}"
        if override is not None:
            relation = "is redundant with" if override else "contradicts"
            dec = unsafe_dec if override else opt_out_dec
            raise SemanticError(
                f"{dec} {relation} the '{trait}' base class on "
                f"'{record.name}' -- use one or the other",
                record.loc)
        # The marker base asserts an unconditional structural claim; the
        # conditional override asserts a per-type-param one. They conflict.
        if override_when is not None:
            raise SemanticError(
                f"a conditional @unsafe_{trait.lower()}(if_params_...) conflicts "
                f"with the '{trait}' base class on '{record.name}' -- use one or "
                f"the other", record.loc)
        if not structural_ok:
            offending = next(
                (f for f in record_info.fields if not field_ok(f.type)), None)
            if offending is not None:
                detail = f"field '{offending.name}: {offending.type}'"
                offending_type = offending.type
            else:
                parent = next(
                    (p for p in record_info.parents if not field_ok(p)), None)
                detail = f"base class '{parent}'"
                offending_type = parent
            send = trait == "Send"
            chain = (why_not_send(offending_type) if send
                     else why_not_sync(offending_type)) if offending_type is not None else None
            chain_detail = f"\n{render_chain(chain, send)}" if chain is not None else ""
            raise SemanticError(
                f"Class '{record.name}' declares {trait} but {detail} is "
                f"not {trait}{chain_detail}",
                record.loc)

    def _check_throwable_conformance(self, record: TpyRecord, record_info: 'RecordInfo') -> None:
        """The Throwable rules over the Throwable-implementer facts
        `classify_throwable` set."""
        inherits_base_exception = record_info.inherits_base_exception
        self._check_no_return_exception_parent(record, record_info)
        if record_info.is_return_exception:
            self._check_return_exception_base(record, record_info)
        if not record_info.implements_throwable:
            return
        qname = record_info.qualified_name()
        # BaseException itself is the unique root direct implementer.
        if qname != qnames.BASE_EXCEPTION and not inherits_base_exception:
            raise SemanticError(
                f"Exception class '{record.name}' implements Throwable but does "
                f"not inherit BaseException; use 'class {record.name}(Exception)' "
                f"or another BaseException subclass as the base. Throwable is "
                f"the ABI protocol; concrete exception classes extend through "
                f"BaseException, which provides `message` and the standard "
                f"`__str__` / `what()` shape.",
                record.loc,
            )
        # A raised exception is copied (rethrow, `except E as e`); the check
        # reads the solved nocopy of the records it holds.
        record_type = NominalType(
            record.name, (), False, qname, False,
        )
        self.ctx.after_types(
            lambda: self._check_exception_copyable(record, record_type))
        # User overrides of the auto-emitted ABI methods would silently
        # produce a C++ redefinition; @native classes are exempt (codegen
        # skips their structs entirely, the runtime macro provides the
        # overrides).
        if not record_info.is_native:
            for method in record.methods:
                if method.name in qnames.THROWABLE_ABI_METHODS:
                    raise SemanticError(
                        f"Throwable subclass '{record.name}' cannot define "
                        f"'{method.name}': the Throwable ABI methods "
                        f"(clone/__raise__/what) are codegen-emitted "
                        f"automatically and a user override would collide. "
                        f"Remove this method to let the auto-emit provide it.",
                        method.loc or record.loc,
                    )

    def _check_exception_copyable(self, record: TpyRecord,
                                  record_type: NominalType) -> None:
        cause = self.ctx.non_copyable_cause(record_type)
        if cause is None:
            return
        raise SemanticError(
            f"Exception class '{record.name}' cannot be copied: "
            f"{self.ctx.non_copyable_text(record_type, cause)}; exceptions "
            f"must be copyable",
            record.loc,
        )

    def _check_no_return_exception_parent(self, record: TpyRecord,
                                          record_info: 'RecordInfo') -> None:
        """A return exception is handled by EXACT type -- `except Base` never
        takes a `Sub` -- so a subclass would add no dispatch, only a second
        struct to keep in step; and one without the marker would be a thrown
        exception over a base that is not Throwable. Read the parent's marker
        off its protocols, not its flag: a parent declared later in the module
        has not been through this pass yet."""
        for parent in record_info.parents:
            parent_info = self.ctx.registry.get_record_for_type(parent)
            if parent_info is None:
                continue
            if return_exception_marker(parent_info) is not None:
                raise SemanticError(
                    f"'{record.name}' cannot subclass '{parent_info.name}': a "
                    f"return-only exception (ReturnException) is handled by "
                    f"exact type and cannot be subclassed; declare "
                    f"'class {record.name}(Exception, ReturnException)' on its "
                    f"own",
                    record.loc)

    def _check_return_exception_fields(self, record: TpyRecord,
                                       record_info: 'RecordInfo') -> None:
        """A field that re-declares one of the thrown ancestors' fields keeps
        its type: `str(e)` is rendered from `message`, and a differently typed
        one would silently print nothing where CPython prints the value."""
        if not record_info.is_return_exception or record_info.is_native:
            return
        for anc in self.ctx.registry.iter_ancestor_records(record_info):
            if self.ctx.registry.is_struct_base(record_info, anc):
                continue
            for inherited in anc.fields:
                for fld in record.fields:
                    if fld.name == inherited.name and fld.type != inherited.type:
                        raise SemanticError(
                            f"Field '{fld.name}' of return-only exception "
                            f"'{record.name}' must be '{inherited.type}' "
                            f"(str() reads it); got '{fld.type}'",
                            fld.loc or record.loc)

    def _check_return_exception_base(self, record: TpyRecord,
                                     record_info: 'RecordInfo') -> None:
        """A return exception's C++ struct swaps its one `Exception` base for
        the non-throwable value base, so any other class parent -- a concrete
        exception like `ValueError`, or a user exception class -- would drag
        the Throwable hierarchy back in."""
        if record_info.is_native:
            return
        parents = [p.qualified_name() for p in record_info.parents
                   if isinstance(p, NominalType)]
        if parents != [qnames.EXCEPTION]:
            raise SemanticError(
                f"ReturnException class '{record.name}' must derive directly "
                f"from Exception: 'class {record.name}(Exception, "
                f"ReturnException)'",
                record.loc)

    def validate_method_error_returns(self, record: TpyRecord) -> None:
        """Validate @error_return(E) on methods references a ReturnException type.

        Deferred from register_record because ReturnException markers are set
        during validate_record_inheritance, which runs after register_record.
        """
        for method in record.methods:
            if method.error_return and not is_return_exception(method.error_return):
                raise SemanticError(
                    f"'{method.error_return}' is not a ReturnException type; "
                    f"@error_return requires a ReturnException exception",
                    method.loc
                )

    def validate_record_field_protocols(self, record: TpyRecord) -> None:
        """Re-validate record field + method-signature types now that all
        protocols and sibling records are registered.

        register_record validates fields before protocols register, so checks
        that depend on protocol_info_of (e.g. Optional[@dynamic protocol]
        rejection) and on sibling records' methods (Hashable/Equatable
        conformance for dict-key / set-element gating) silently pass. This
        second pass re-runs validate_type on each field and on every method
        param / return type so those checks fire correctly. Their bounds were
        queued by the first pass.
        """
        is_generic = bool(record.type_params)
        for fld in record.fields:
            if fld.type is None:
                continue
            fld.type = self.type_ops.validate_type(
                fld.type, allow_type_param_ref=is_generic, loc=fld.loc,
                check_bounds=False)
        for method in record.methods:
            loc = method.loc or record.loc
            method.params = [
                (n, ptype if ptype is None else self.type_ops.validate_type(
                    ptype, allow_type_param_ref=(
                        is_generic or contains_type_param(ptype)),
                    loc=loc, check_bounds=False))
                for n, ptype in method.params]
            if method.return_type is not None:
                method.return_type = self.type_ops.validate_type(
                    method.return_type, allow_type_param_ref=(
                        is_generic or contains_type_param(method.return_type)),
                    loc=loc, check_bounds=False)

    def prune_value_property_clones(self, record: TpyRecord) -> None:
        """Drop the mutable getter clone of a @property whose return is a
        value type readonly protects nothing in (`readonly_protects`) -- a
        single const overload suffices (no T& vs const T& aliasing
        distinction), and keeping both emits two identical const C++
        signatures (redefinition error). A value holding a reference (a
        tuple / Optional with a record element) keeps both: a mutable
        receiver may write through its result.

        Runs with validate_value_type_fields, after the protocol pass, so
        user-record ValueType flags are authoritative (register_record is
        too early: a value record's flag is not yet set there).
        """
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None or not record_info.properties:
            return
        for prop_name, prop_info in record_info.properties.items():
            ret = prop_info.getter.return_type
            if (ret is not None and ret.is_value_type()
                    and not readonly_protects(ret)):
                record.methods = [
                    m for m in record.methods
                    if not (m.is_property_getter and m.name == prop_name
                            and m.is_auto_readonly_mutable_clone)
                ]
                # Every accessor FunctionInfo carries a live body: the pruned
                # clone's leaves with it, so the surviving clone is the getter.
                live = [fi for fi in prop_info.accessors
                        if not (fi.is_property_getter and fi.root.body is not None
                                and fi.root.body.is_auto_readonly_mutable_clone)]
                if any(fi.is_property_getter for fi in live):
                    prop_info.accessors = live

    def name_record_method_variants(self, record: TpyRecord) -> None:
        """Give each TPy-bodied variant of `record`'s method and operator
        dunder sets its own C++ name (`name_overload_variants`), so a call
        the program writes names the variant sema picked; the plain name
        stays as one forwarder per variant for C++'s own callers. Runs after
        `validate_record_inheritance`, base before subclass: the names
        reserved against are the whole emitted member namespace over the MRO.

        A member `record` declares under a variant name it inherits
        (`Child.m__int32` beside `Base`'s `m(int32)` variant) is refused: it
        would hide the variant from the calls that name it. Only source
        names are refused; a generated name avoids the taken ones.

        A clone family (an `@auto_readonly` / `auto_own` pair, which C++
        tells apart by the receiver) shares one name. A method implementing
        a slot of a `@dynamic` base may not be a set: the slot is one
        virtual, and its override is chosen by the name C++ calls.

        Every record's receiver pairs get their frame names
        (`_name_receiver_twin_frames`), a native or builtin-keyed one's
        included: its TPy-bodied pairs emit frames too."""
        ri = self.ctx.registry.get_record(record.name)
        if ri is None:
            return
        if ri.is_native or ri.builtin_type_key:
            self._name_receiver_twin_frames(ri, self._record_member_names(ri))
            return
        inherited = self.ctx.registry.inherited_variants(ri)
        for member, loc in _own_member_names(ri).items():
            if member in inherited:
                owner, variant_fi = inherited[member]
                shown = self.compat.variant_text(variant_fi.name, variant_fi)
                raise SemanticError(
                    f"'{record.name}.{member}' has the same name the compiler "
                    f"gives the inherited variant '{owner.name}.{shown}'; "
                    f"rename it", loc or record.loc)
        reserved = self._record_member_names(ri) | frozenset(inherited)
        sets: list[tuple[str, list[list[FunctionInfo]]]] = []
        for name, infos in ri.methods.items():
            if any(fi.is_property_getter or fi.is_property_setter
                   for fi in infos):
                continue
            families = _clone_families(infos)
            if len(families) > 1:
                sets.append((name, families))
        for name, families in sets:
            slot = self.protocols.dynamic_protocol_of_member(ri, name)
            if slot is not None:
                decl = next((fam[0].variant_decl for fam in families
                             if fam[0].variant_decl is not None), None)
                raise SemanticError(
                    f"'{record.name}.{name}' implements @dynamic protocol "
                    f"method '{slot}.{name}' and cannot be a @dispatch set; "
                    f"give the other variants different names",
                    (decl.loc if decl is not None else None) or record.loc)
            named = []
            for family in families:
                head = family[0]
                decl = head.variant_decl
                if decl is None or not _emits_own_variant(decl):
                    continue
                named.append(family)
            name_overload_variants([family[0] for family in named], reserved)
            for family in named:
                variant = family[0].variant_cpp_name
                if variant is None:
                    continue
                reserved = reserved | {variant}
                for fi in family:
                    fi.root._variant_cpp_name = variant
                    if fi.root._compiler_spelling:
                        # The operator's own spelling would leave the pick
                        # to C++ again: a named dunder renders as its call.
                        fi.cpp_template = _member_call_template(variant, fi)
        self._name_receiver_twin_frames(ri, reserved)

    def _name_receiver_twin_frames(self, ri: RecordInfo,
                                   reserved: frozenset[str]) -> None:
        """Give the mutable member of each receiver pair of `ri` its own
        frame name (`FunctionInfo.frame_cpp_name`), clear of `reserved` --
        every member and variant name, the names the record's other frames
        are spelled from -- and tell each family member the frames of its
        whole family. Runs after the variants are named."""
        taken = set(reserved)
        groups = [*ri.methods.values(),
                  *(prop.accessors for prop in ri.properties.values())]
        for infos in groups:
            for family in _clone_families(infos):
                if len(family) < 2:
                    continue
                # The member that keeps the plain frame name: the readonly
                # one, else the lending one of a consuming pair.
                head = next((fi for fi in family if fi.emits_const),
                            next((fi for fi in family if not fi.is_consuming),
                                 family[0]))
                for fi in family:
                    if fi is head or fi.root._twin_frame_cpp_name:
                        continue
                    suffix = "__own" if fi.is_consuming else "__mut"
                    fi.root._twin_frame_cpp_name = unique_cpp_name(
                        f"{fi.variant_cpp_name or fi.name}{suffix}", taken)
                frames = tuple(fi.frame_cpp_name for fi in family)
                for fi in family:
                    fi.root._family_frame_names = frames

    def _record_member_names(self, ri: RecordInfo) -> frozenset[str]:
        """Every C++ member name `ri`'s struct and its bases declare from
        their source: the methods, fields, properties and their
        `set_<prop>` setters, class constants and the members codegen adds
        itself (inherited variant names: `inherited_variants`)."""
        names: set[str] = {"size", "begin", "end", "__tpy_owned_",
                           "__tpy_class_name__"}
        for owner in (ri, *self.ctx.registry.iter_ancestor_records(ri)):
            names.update(_own_member_names(owner))
        return frozenset(names)

    def validate_value_type_fields(self, record: TpyRecord) -> None:
        """Validate that all fields of a ValueType record are themselves value types,
        and that any parent class is also a value type.

        Called in a second pass after all records have been processed, so that
        ValueType records defined later in the same module are already registered.
        """
        record_info = self.ctx.registry.get_record(record.name)
        if record_info is None or not record_info.is_value_type:
            return
        for p in record_info.parents:
            if not p.is_value_type():
                raise SemanticError(
                    f"ValueType class '{record.name}': parent '{p}' is not a value type",
                    record.loc
                )
        # A type parameter in a field answers through the record's bound.
        with self.ctx.record_scope(record):
            for fld in record_info.fields:
                if not self._is_field_value_type(fld.type):
                    # A type whose own shape is a value (a tuple, union,
                    # Optional or recursive alias) is refused for a part it
                    # holds.
                    what = (f"has type '{fld.type}', which holds a reference type"
                            if fld.type.is_value_type()
                            else f"has non-value type '{fld.type}'")
                    raise SemanticError(
                        f"ValueType class '{record.name}': field '{fld.name}' "
                        + what,
                        fld.loc
                    )
        # Value types are immutable, so fields can only be set in __init__;
        # an explicit one is required (no synthesized aggregate ctor) to keep
        # construction CPython-portable. @native value types are constructed
        # on the C++ side and carry no TPy __init__. Checked after the
        # structural validations so a bad parent/field is reported first.
        # has_init covers own and inherited __init__.
        if not (record_info.has_init or record_info.is_native):
            raise SemanticError(
                f"ValueType class '{record.name}' must define an explicit __init__",
                record.loc
            )

    def _is_field_value_type(self, typ: TpyType) -> bool:
        """Whether a field type satisfies the ValueType constraint: the bound
        `T: ValueType` answers, so a tuple, union or Optional counts only
        when every part does."""
        return self.protocols.type_conforms_to_protocol(
            typ, VALUE_TYPE_PROTOCOL)

    def _check_multi_base_order(self, record: TpyRecord, record_info: RecordInfo) -> None:
        """Verify that source base-declaration order matches C3 linearization order.

        C3's local precedence invariant normally guarantees this, so the check is
        defensive -- but it also enforces Q4-style "no silent reordering": if ever
        the two diverge (e.g. due to a transitional linearization bug), the user
        sees an error directing them to reorder, rather than codegen silently
        emitting a different C++ subobject construction order.
        """
        positions = [
            next(i for i, anc in enumerate(record_info.mro_ancestors) if same_base_type(p, anc))
            for p in record_info.parents
        ]
        for i in range(1, len(positions)):
            if positions[i] <= positions[i - 1]:
                src_names = [
                    p.name if isinstance(p, NominalType) else str(p)
                    for p in record_info.parents
                ]
                raise SemanticError(
                    f"Base-class order for '{record.name}' differs from C3 linearization: "
                    f"source order {src_names} is not MRO-compatible. Reorder bases to match MRO.",
                    record.loc
                )

    def _find_unique_init_parent(self, record_info: RecordInfo) -> NominalType | None:
        """Return the parent whose __init__ this record can inherit, or None.

        Returns None when the record itself has __init__ or is_native, when
        no parent has __init__, when more than one does, or when the candidate
        is generic (would leak unsubstituted type params). Own fields are
        allowed only with a default: the inherited C++ constructor builds
        them from their member initializer, and a field without one would be
        left for the caller to read uninitialized.

        A refusal of a class without `__init__` is recorded on
        `record_info.init_inherit_blocker` for the diagnostic on arguments
        passed through it.
        """
        if record_info.has_init or not record_info.parents:
            return None

        def refuse(kind: InitInheritBlock, name: str | None = None) -> None:
            record_info.init_inherit_blocker = InitInheritBlocker(kind, name)

        blocker = next((f.name for f in record_info.fields
                        if f.default_expr is None), None)
        if blocker is not None:
            refuse(InitInheritBlock.FIELD_WITHOUT_DEFAULT, blocker)
            return None
        if record_info.is_native:
            refuse(InitInheritBlock.NATIVE)
            return None
        found: NominalType | None = None
        skipped: InitInheritBlocker | None = None
        for parent in record_info.parents:
            if not isinstance(parent, NominalType):
                continue
            parent_info = self.ctx.registry.get_record_for_type(parent)
            if parent_info is None:
                continue
            if not parent_info.has_init:
                skipped = skipped or InitInheritBlocker(
                    InitInheritBlock.BASE_WITHOUT_INIT, parent_info.name)
                continue
            # No `Exception(message)` to inherit on a return exception.
            if not self.ctx.registry.is_struct_base(record_info, parent_info):
                skipped = skipped or InitInheritBlocker(
                    InitInheritBlock.RETURN_EXCEPTION)
                continue
            # A generic parent is inheritable only as a concrete instantiation
            # (`class Sub(Base[14])`): the type args then substitute the init
            # params to concrete types at the copy site. A bare/unbound generic
            # base would leak unsubstituted params, so it stays excluded.
            if parent_info.type_params and (
                    len(parent.type_args) != len(parent_info.type_params)):
                refuse(InitInheritBlock.BARE_GENERIC_BASE, parent_info.name)
                return None
            if found is not None:
                refuse(InitInheritBlock.SEVERAL_INIT_BASES)
                return None
            found = parent
        if found is None and skipped is not None:
            record_info.init_inherit_blocker = skipped
        return found

    def _check_field_shadowing(self, record: TpyRecord, record_info: RecordInfo) -> None:
        """Warn when the record's own field shadows an inherited one."""
        for fld in record.fields:
            for anc_rec in self.ctx.registry.iter_field_ancestors(record_info):
                if any(af.name == fld.name for af in anc_rec.fields):
                    self.ctx.warning_from_loc(
                        f"Field '{fld.name}' in '{record.name}' shadows "
                        f"inherited field from '{anc_rec.name}'; use "
                        f"'{anc_rec.name}.{fld.name}' to access the ancestor's",
                        fld.loc or record.loc,
                    )
                    break

    def _check_type_param_member_names(self, record: TpyRecord,
                                       record_info: RecordInfo) -> None:
        """Refuse a class type parameter named like a member of the class
        or of an ancestor, or like the class or an ancestor class itself.
        In the generated C++ a member of a non-dependent base -- and every
        class's own name, which C++ makes a member -- wins name lookup over
        the template parameter, so the body would silently read the member
        instead (BUGS.md#int-tparam-hidden-by-inherited-member)."""
        if not record_info.type_params:
            return
        registry = self.ctx.registry
        for owner in (record_info, *registry.iter_ancestor_records(record_info)):
            own = registry.own_member_names(owner)
            for param in record_info.type_params:
                if param == bare_name(owner.name):
                    where = ("its own class" if owner is record_info else
                             f"the class '{owner.name}' it inherits from")
                elif param in own or registry.declares_nested_type(owner, param):
                    where = (f"its member '{owner.name}.{param}'"
                             if owner is record_info else
                             f"the member '{owner.name}.{param}' it inherits")
                else:
                    continue
                raise SemanticError(
                    f"type parameter '{param}' of '{record.name}' has the "
                    f"name of {where}; rename one",
                    record.loc,
                )
        # A @dynamic protocol is a C++ base class, and so is each @dynamic
        # protocol it extends; a structural protocol is only a concept.
        pending = [proto for proto, _ in registry.iter_dynamic_protocols(record_info)]
        seen: set[str] = set()
        while pending:
            proto = pending.pop()
            info = protocol_info_of(proto)
            if info is None or not info.is_dynamic or info.qualified_name() in seen:
                continue
            seen.add(info.qualified_name())
            proto_name = bare_name(proto.name)
            if proto_name in record_info.type_params:
                raise SemanticError(
                    f"type parameter '{proto_name}' of '{record.name}' has the "
                    f"name of the protocol '{proto_name}' it implements; rename one",
                    record.loc,
                )
            pending.extend(info.parent_protocols)

    def validate_multi_base_init_calls(self, record: TpyRecord, record_info: RecordInfo) -> None:
        """The child's `__init__` must meet each base's `base_init_duty`
        (the single-base rule, per base): a skipped CALL base is a warning
        (`skipped_base_init_warning`), and any skipped base must have a C++
        default constructor.
        BaseN.__init__(self, ...) covers each base by name;
        super().__init__(...) covers only the MRO-first base with __init__
        (v2.3: MRO-aware resolution), so other bases still need explicit
        BaseN.__init__ calls.

        Runs after __init__ body analysis so every call carries the direct
        base it initializes (expr.base_init_direct_base, set by MethodAnalyzer).
        Scope: multi-base classes only. Single-base inheritance uses the
        existing super().__init__() path.
        """
        if len(record_info.parents) < 2:
            return
        # Only one initializing base means sister bases default-construct via
        # `using <Base>::<Base>;` -- no explicit per-base call needed.
        if record_info.inherits_init_from is not None:
            return
        init_method = record.init_method
        base_duties: list[tuple[str, NominalType, BaseInitDuty]] = []
        for p in record_info.parents:
            duty = self.ctx.registry.base_init_duty(record_info, p)
            if duty is BaseInitDuty.NONE:
                continue
            assert isinstance(p, NominalType)
            p_info = self.ctx.registry.get_record_for_type(p)
            assert p_info is not None
            base_duties.append((p_info.name, p, duty))
        bases_with_init = [(n, p) for n, p, d in base_duties
                           if d is BaseInitDuty.CALL]

        # Child must define __init__ to call them.
        if init_method is None:
            if not bases_with_init:
                return
            names = ", ".join(n for n, _ in bases_with_init)
            raise SemanticError(
                f"Multi-base class '{record.name}' inherits __init__ from bases ({names}); "
                f"define '{record.name}.__init__' and invoke each base's __init__ explicitly "
                f"(via BaseN.__init__(self, ...); super().__init__(...) covers the MRO-first base only).",
                record.loc,
            )

        def base_name_of(stmt: TpyStmt) -> str | None:
            if not isinstance(stmt, TpyExprStmt):
                return None
            expr = stmt.expr
            if not (isinstance(expr, TpyMethodCall) and expr.method == "__init__"):
                return None
            base = expr.base_init_direct_base
            if base is None:
                return None
            base_info = self.ctx.registry.get_record_for_type(base)
            return base_info.name if base_info is not None else None

        call_sequence: list[tuple[str, TpyExprStmt]] = []
        for stmt in init_method.body:
            n = base_name_of(stmt)
            if n is not None:
                assert isinstance(stmt, TpyExprStmt)
                call_sequence.append((n, stmt))

        # A call nested in control flow never reaches here: the __init__ body
        # check rejects every base init outside the leading statements.
        loc = init_method.loc or record.loc
        for p, duty in skipped_base_inits(self.ctx.registry, record_info, init_method):
            if duty is BaseInitDuty.CALL:
                warn = skipped_base_init_warning(
                    self.ctx.registry, record_info, p, init_method, single_base=False)
                if warn is not None:
                    self.ctx.warning_from_loc(warn, loc)
                    continue
            msg = skipped_base_ctor_error(
                self.ctx.registry, record.name, p, init_method, single_base=False)
            if msg is not None:
                raise SemanticError(msg, loc)

        # Warn when the source order of the calls disagrees with declaration
        # order. Codegen hoists them into the MIL in declaration order regardless
        # (C++ runs base ctors that way no matter how the list is written), so
        # the user's source order is misleading: argument evaluation order
        # shifts too.
        declared_rank: dict[str, int] = {}
        for p in record_info.parents:
            p_info = self.ctx.registry.get_record_for_type(p)
            if p_info is not None:
                declared_rank.setdefault(p_info.name, len(declared_rank))
        for i in range(1, len(call_sequence)):
            prev_name, _ = call_sequence[i - 1]
            curr_name, curr_stmt = call_sequence[i]
            if prev_name in declared_rank and curr_name in declared_rank:
                if declared_rank[curr_name] < declared_rank[prev_name]:
                    self.ctx.warning(
                        f"Base __init__ calls in '{record.name}.__init__' are written "
                        f"out of declaration order ('{curr_name}' after '{prev_name}', "
                        f"but '{curr_name}' is declared before '{prev_name}'). C++ runs "
                        f"base constructors -- and evaluates their argument expressions "
                        f"-- in declaration order regardless; rewrite the calls in "
                        f"declaration order to match runtime behavior.",
                        curr_stmt,
                    )
                    break

    def _check_multi_base_method_conflicts(self, record: TpyRecord, record_info: RecordInfo) -> None:
        """Error when two direct-parent chains provide the same method name and
        the child does not override it.

        For each direct parent p, compute the set of method names reachable via p
        (p's own methods plus everything visible up p's own MRO). Any method that
        appears in more than one parent's set must be overridden by the child.
        __init__/__del__ are exempt: they are never polymorphically inherited, and
        the child's body must explicitly call each base's constructor/destructor.
        """
        parent_method_sets: list[tuple[str, set[str]]] = []
        for p in record_info.parents:
            if not isinstance(p, NominalType):
                continue
            p_rec = self.ctx.registry.get_record_for_type(p)
            if p_rec is None:
                continue
            names: set[str] = set(p_rec.methods.keys())
            for anc_rec in self.ctx.registry.iter_ancestor_records(p_rec):
                names.update(anc_rec.methods.keys())
            parent_method_sets.append((p_rec.name, names))

        own_methods = set(record_info.methods.keys())
        for i in range(len(parent_method_sets)):
            for j in range(i + 1, len(parent_method_sets)):
                p1_name, p1_methods = parent_method_sets[i]
                p2_name, p2_methods = parent_method_sets[j]
                for m in sorted(p1_methods & p2_methods):
                    if m in ("__init__", "__del__"):
                        continue
                    if m in own_methods:
                        continue
                    raise SemanticError(
                        f"Method '{m}' defined by both '{p1_name}' and '{p2_name}' "
                        f"(bases of '{record.name}'); '{record.name}' must override to disambiguate.",
                        record.loc
                    )

    def _compose_parent_mro(self, parent_type: TpyType, parent_info: RecordInfo,
                            entries: list[TpyType]) -> list[TpyType]:
        """`parent_info`'s MRO entries restated through the edge
        `parent_type` names it by (see `compute_mro_ancestors`)."""
        edge = self.protocols.get_parent_type_subst(parent_type, parent_info)
        if not edge:
            return entries
        return [self.type_ops.substitute_type_params(e, edge) for e in entries]

    def _has_circular_inheritance(self, record_info: RecordInfo,
                                  parent: NominalType) -> bool:
        """Check if `record_info` is reachable from `parent` via any ancestor
        chain -- by identity, so a base sharing the class's name
        (`class Inner(m.Outer.Inner)`) is no cycle."""
        registry = self.ctx.registry
        visited: set[int] = set()
        stack: list[NominalType] = [parent]
        while stack:
            current = registry.get_record_for_type(stack.pop())
            if current is None or id(current) in visited:
                continue
            if current is record_info:
                return True
            visited.add(id(current))
            stack.extend(p for p in current.parents if isinstance(p, NominalType))
        return False

    def _check_method_hiding(self, record: TpyRecord, record_info: RecordInfo,
                              skip_names: set[str] | None = None) -> None:
        """Warn when child class defines method with same name as parent.

        In Python, methods use dynamic dispatch (virtual by default).
        In C++, methods use static dispatch (non-virtual by default).
        This causes different behavior when a parent method calls self.method().
        Which redefinitions count is `ProtocolChecker.statically_hidden`, the
        fact the upcast warning reads too.

        skip_names: method names to skip (e.g. @override methods handled separately).
        """
        for method_name in record_info.methods:
            if skip_names and method_name in skip_names:
                continue  # @override methods are checked (with better messages) separately
            ancestor = self._mro_ancestor_with_method(record_info, method_name)
            if ancestor is None:
                continue
            hidden = self.protocols.statically_hidden(record_info, method_name, ancestor)
            if hidden is None:
                continue
            # A builtin class cannot be made a @dynamic protocol.
            remedy = ("" if hidden.is_native else
                      f"; make '{hidden.name}' a @dynamic protocol for runtime dispatch")
            self.ctx.warning(
                f"Method '{record.name}.{method_name}' hides "
                f"'{hidden.name}.{method_name}' -- any "
                f"'{hidden.name}' reference will call "
                f"'{hidden.name}.{method_name}', not "
                f"'{record.name}.{method_name}' (differs from Python's dynamic dispatch)"
                f"{remedy}",
                record
            )

    def _zero_arg_variant(self, overloads: 'list[FunctionInfo]', name: str
                          ) -> 'tuple[FunctionInfo | None, str | None]':
        """The variant of dunder set `overloads` the explicit call
        `x.<name>()` resolves to, ranked as that call ranks it (a mutable
        receiver), for the definition-site result check; the call's
        ambiguity error text where two variants tie; (None, None) when no
        variant takes it."""
        try:
            fi = call_ranking(self.ctx, self.protocols, self.type_ops,
                              self.compat).resolve(
                overloads, [], is_readonly_receiver=False)
        except OverloadAmbiguityError as e:
            return None, self.compat.ambiguous_overload_text(name, e.candidates)
        return fi, None

    def _refuse_writing_readonly_dunders(self, record: TpyRecord,
                                         record_info: RecordInfo) -> None:
        """`refuse_writing_readonly_dunder` over the record's own variants,
        once every class is registered (a `**kwargs: Unpack[TD]` reads the
        TypedDict's fields)."""
        own = IdentitySet(record.methods)
        for name in ("__bool__", "__len__", *sorted(COMPARISON_DUNDERS)):
            prop = record_info.properties.get(name)
            getters = ([fi for fi in prop.accessors if fi.is_property_getter]
                       if prop is not None else [])
            for fi in (*record_info.get_method_overloads(name), *getters):
                decl = fi.variant_decl
                if decl is None or decl not in own:
                    continue
                # An `@auto_readonly` pair's mutable half runs the readonly
                # half's body, so only a declared `@readonly(False)` writes.
                refuse_writing_readonly_dunder(
                    name, fi.params, decl.readonly_opt_out,
                    self.ctx.registry, decl.loc or record.loc,
                    consumes=decl.is_consuming)

    def _check_truth_dunder_results(self, record: TpyRecord,
                                    record_info: RecordInfo) -> None:
        """A `__bool__` whose result can never be a bool, or a `__len__`
        whose result can never be an integer, compiles, but CPython's truth
        test of it raises TypeError (so does TPy's): warn at the
        definition. Only the variant the explicit zero-argument call
        resolves to counts, and a result whose active value may be valid
        (an Optional, a union, an `Any`, a type parameter) is checked by the
        runtime test on that value."""
        warned: set[str] = set()
        for method in record.methods:
            if (method.name not in ("__bool__", "__len__")
                    or method.name in warned):
                continue
            fi, _ = self._zero_arg_variant(
                record_info.get_method_overloads(method.name), method.name)
            if fi is None:
                continue
            ret = unwrap_readonly(unwrap_own(fi.return_type))
            if self._truth_result_may_be_valid(method.name, ret):
                continue
            expected = "bool" if method.name == "__bool__" else "an integer"
            self.ctx.warning_from_loc(
                f"'{record.name}.{method.name}' returns '{ret}', not "
                f"{expected}: CPython raises TypeError when a "
                f"'{record.name}' is truth-tested",
                method.loc or record.loc)
            warned.add(method.name)

    def _truth_result_may_be_valid(self, method: str, ret: TpyType) -> bool:
        return truth_result_may_be_valid(self.ctx.registry, method, ret)

    def _check_override_annotations(self, record: TpyRecord, record_info: RecordInfo) -> None:
        """Validate @override-annotated methods.

        Errors if the method does not exist in any parent class or implemented protocol.
        Warns if the override is non-polymorphic (parent class, not @dynamic protocol).
        """
        override_methods = {m.name: m for m in record.methods if m.is_override}

        for method_name, method in override_methods.items():
            parent_info = self._mro_ancestor_with_method(record_info, method_name)
            found_in_parent = parent_info.name if parent_info is not None else None

            # Check each explicitly implemented protocol for the method
            found_in_protocol: str | None = None
            found_in_dynamic_protocol = False
            for proto_type in record_info.implemented_protocols:
                all_proto_methods = self.protocols.collect_protocol_methods(
                    protocol_info_of(proto_type))
                if any(m.name == method_name for m in all_proto_methods):
                    found_in_protocol = proto_type.name
                    found_in_dynamic_protocol = getattr(proto_type, 'is_dynamic_protocol', False)
                    break

            if not found_in_parent and not found_in_protocol:
                raise SemanticError(
                    f"Method '{record.name}.{method_name}' is marked @override "
                    f"but does not override any parent class or protocol method",
                    method.loc or record.loc,
                )

            # Non-polymorphic warning: only for parent class overrides (not
            # protocol implementations), on the lost-override fact the hiding
            # and upcast warnings read.
            hidden = (self.protocols.statically_hidden(
                record_info, method_name, parent_info)
                if parent_info is not None else None)
            if hidden is not None:
                # Nothing to suggest when the method already dispatches
                # dynamically, or the parent is a builtin class.
                suffix = ("" if found_in_dynamic_protocol or hidden.is_native
                          else " Use a @dynamic protocol for runtime dispatch.")
                self.ctx.warning_from_loc(
                    f"Method '{record.name}.{method_name}' overrides '{hidden.name}.{method_name}' "
                    f"but the override is non-polymorphic. '{hidden.name}'-typed references "
                    f"will call '{hidden.name}.{method_name}', not '{record.name}.{method_name}'."
                    f"{suffix}",
                    method.loc or record.loc,
                )

    def _mro_ancestor_with_method(self, record_info: RecordInfo,
                                  method_name: str) -> RecordInfo | None:
        for anc_rec in self.ctx.registry.iter_ancestor_records(record_info):
            # No reference typed as a non-base ancestor can hold this record,
            # so there is nothing for a same-named method to hide or override.
            if not self.ctx.registry.is_struct_base(record_info, anc_rec):
                continue
            if anc_rec.get_method(method_name) is not None:
                return anc_rec
        return None

    def _is_inheritable_builtin(self, typ: TpyType) -> bool:
        """Check if a type is a builtin type that can be inherited from."""
        qname = typ.qualified_name()
        if qname is None:
            return False
        return self.ctx.registry.get_builtin_record(qname) is not None

    def refuse_readonly_self_requirements(self,
                                          protocol: TpyProtocol) -> None:
        """A readonly `self` on a protocol requirement, however spelled
        (`Self` or the protocol's own name, an alias, a string), is not
        supported yet: the requirement would promise a receiver-only
        readonly that conformance cannot compare. `@readonly` is the lever
        only where it promises nothing more: every parameter already is what
        `@readonly` makes it (`param_readonly_as_declared`), asked once the
        value records are known."""
        for msig in protocol.methods:
            if isinstance(msig.self_annotation, ReadonlyType):
                self._refuse_readonly_self_requirement(msig, protocol)

    def refuse_writing_readonly_requirements(
            self, protocol: TpyProtocol,
            resolved_methods: list[MethodSignature]) -> None:
        """`refuse_writing_readonly_dunder` over the protocol's own
        requirements, on the parameters `register_protocol` resolved for
        this declaration, once the value records are known: an `Own[V]` of
        a ValueType record declared later moves nothing in."""
        for msig, resolved in zip(protocol.methods, resolved_methods,
                                  strict=True):
            refuse_writing_readonly_dunder(
                msig.name, resolved.param_infos(), msig.readonly_opt_out,
                self.ctx.registry, msig.loc or protocol.loc,
                consumes=isinstance(msig.self_annotation,
                                    (OwnType, AutoOwnType)))

    def _refuse_readonly_self_requirement(self, msig: MethodSignature,
                                          protocol: TpyProtocol) -> None:
        what = (f"'self: readonly[Self]' is not supported on protocol "
                f"methods yet ('{msig.name}' of '{protocol.name}')")
        loc = msig.loc or protocol.loc
        if all(param_readonly_as_declared(self.type_ops.resolve_type(
                t, protocols_only=True)) for _, t in msig.params):
            raise SemanticError(f"{what}; mark the method @readonly", loc=loc)
        raise SemanticError(
            f"{what}: a requirement that takes only its receiver readonly "
            f"and its parameters writable cannot be declared on a protocol "
            f"yet; declare the method without 'readonly[Self]'", loc=loc)

    def register_protocol(self, protocol: TpyProtocol) -> None:
        """Register a protocol type (without validating parents yet)."""
        # Resolve implicit readonly and cross-module protocol flags on method
        # signatures. resolve_type backfills is_protocol / _module_qname on
        # NominalType references to other protocols (e.g. Iterator[T] in
        # Iterable[T].__iter__) so that later signature matches can detect
        # protocol returns.
        bounds = self._resolve_type_param_bounds(
            protocol.type_param_bounds, protocol.loc,
            type_params=list(protocol.type_params), protocol_only=True)
        bounds = {n: attach_type_param_bounds(b, bounds) for n, b in bounds.items()}
        protocol.type_param_bounds.update(bounds)
        resolved_methods = []
        for msig in protocol.methods:
            resolved_readonly = msig.is_readonly or (
                msig.name in IMPLICIT_READONLY_METHODS and not msig.readonly_opt_out
            )
            resolved_params = [
                (n, attach_type_param_bounds(
                    self.type_ops.resolve_type(t, protocols_only=True), bounds))
                for n, t in msig.params
            ]
            resolved_return = attach_type_param_bounds(
                self.type_ops.resolve_type(msig.return_type, protocols_only=True),
                bounds)
            resolved_params = [
                (n, self.type_ops.check_spelled_type(t, protocol.loc))
                for n, t in resolved_params]
            resolved_return = self.type_ops.check_spelled_type(
                resolved_return, protocol.loc)
            resolved_methods.append(MethodSignature(
                name=msig.name,
                params=resolved_params,
                return_type=resolved_return,
                is_readonly=resolved_readonly,
                readonly_opt_out=msig.readonly_opt_out,
                cpp_template=msig.cpp_template,
                param_defaults=msig.param_defaults,
                num_posonly_params=msig.num_posonly_params,
                keyword_only_start=msig.keyword_only_start,
            ))
        self._defer_protocol_defaults(protocol, resolved_methods)
        if bounds:
            protocol.fields = [(n, attach_type_param_bounds(t, bounds))
                               for n, t in protocol.fields]
            protocol.parent_protocols = [attach_type_param_bounds(p, bounds)
                                         for p in protocol.parent_protocols]
        protocol.fields = [(n, self.type_ops.check_spelled_type(t, protocol.loc))
                           for n, t in protocol.fields]
        protocol.parent_protocols = [
            self.type_ops.check_spelled_type(p, protocol.loc)
            for p in protocol.parent_protocols]
        info = ProtocolInfo(
            name=protocol.name,
            methods=resolved_methods,
            fields=protocol.fields,
            type_params=protocol.type_params,
            type_param_kinds=list(protocol.type_param_kinds),
            type_param_bounds=bounds,
            parent_protocols=protocol.parent_protocols,
            # Parser stores the raw cpp_concept string; the `::`-prefix
            # normalization happens here so parser does not need to
            # import `typesys.ensure_qualified`.
            cpp_concept=ensure_qualified(protocol.cpp_concept) if protocol.cpp_concept else None,
            is_marker=protocol.cpp_concept is not None and len(resolved_methods) == 0,
            is_dynamic=protocol.is_dynamic,
            is_runtime_checkable=protocol.is_runtime_checkable,
            module=public_module_name(self.ctx.module_name, self.ctx.module_cpp_namespace),
        )
        # Cycle peers' bind_imports captures a reference to a
        # pre-populated ProtocolInfo skeleton; mutate it in place so
        # peers see the freshly-finalized methods / parents.
        decl_exports = self.ctx.module_decl_exports
        if decl_exports is not None:
            existing_skeleton = decl_exports.protocols.get(protocol.name)
            if existing_skeleton is not None:
                info = _adopt_skeleton(existing_skeleton, info)
        self.ctx.registry.register_protocol(info)
        # Queued with this declaration's own resolved methods: a later
        # protocol of the same short name rebinds the name (and refills a
        # shared skeleton's info), not these requirements.
        self.ctx.after_types(
            lambda: self.refuse_writing_readonly_requirements(
                protocol, resolved_methods))
        install_binding(
            self.ctx.module_attributes, protocol.name,
            protocol_kind_for(protocol.is_dynamic), info,
        )
        # Attach ProtocolInfo to the TypeDef registry under a stable qname.
        # User protocols in entry-point modules fall back to `__main__.<name>`,
        # mirroring the record/enum convention.
        attach_dynamic_type_def(
            info.qualified_name(),
            TypeCategory.PROTOCOL,
            protocol=info,
        )
        protocol_registered(info.qualified_name())

    def finalize_protocol_closure(self, protocol: TpyProtocol) -> None:
        """Populate ``ProtocolInfo.transitive_supertypes`` for one protocol.

        Must run after every protocol in the current module is registered
        so in-module parents resolve through their TypeDef; cross-module
        parents resolve too because modules are compiled in topological
        order. A malformed cycle in ``parent_protocols`` is rejected
        elsewhere in sema; ``protocol_ancestors`` terminates on it anyway.
        """
        info = self.ctx.registry.scan_by_short_name(protocol.name)
        if info is None:
            return
        # A parent that is not a protocol: validate_protocol_parents reports it.
        info.transitive_supertypes = frozenset(
            qname for qname, parent_info in protocol_ancestors(info)
            if parent_info is not None)

    def validate_protocol_parents(self, protocol: TpyProtocol) -> None:
        """Validate that all parent protocols are actual protocols.

        Called after all protocols are registered to allow forward references.
        """
        for parent in protocol.parent_protocols:
            parent_info = protocol_info_of(parent)
            if parent_info is None:
                raise SemanticError(
                    f"Protocol '{protocol.name}' inherits from '{parent.name}', "
                    f"which is not a defined protocol",
                    protocol.loc
                )
            # Generic-arity mismatches (missing args, wrong count) are caught
            # earlier by the type-ref resolver. The only case that reaches here
            # is type args supplied to a non-generic parent.
            if not parent_info.type_params and parent.type_args:
                raise SemanticError(
                    f"Protocol '{protocol.name}' inherits from non-generic protocol "
                    f"'{parent.name}' with {len(parent.type_args)} type argument(s)",
                    protocol.loc
                )

    def validate_dynamic_object_safety(self, protocol: TpyProtocol) -> None:
        """Validate that a @dynamic protocol is object-safe for runtime dispatch.

        Checks the full inherited surface (methods + fields from all ancestors),
        since codegen emits all inherited members into the C++ base class.
        After the module's `types` seal: an inherited member is substituted
        at the parent's type arguments.
        """
        if not protocol.is_dynamic:
            return
        info = self.ctx.registry.scan_by_short_name(protocol.name)
        all_methods = self.protocols.collect_protocol_methods(info)
        all_fields = self.protocols.collect_protocol_fields(info)

        # Markerless @dynamic protocols (no methods, no fields) are allowed:
        # they're phylum tags used by the polymorphism predicate to gate
        # things like `Optional[E]` class dispatch via dynamic_cast. The
        # emitted C++ shape is an empty abstract base struct with just a
        # virtual destructor + a trivially-satisfied concept; Adapter and
        # RefAdapter wrap anything. No actual dispatch goes through the
        # vtable in the marker case -- it's purely a sema-level tag.

        for msig in all_methods:
            if _contains_self_type(msig.return_type):
                raise SemanticError(
                    f"@dynamic protocol '{protocol.name}' cannot use Self type "
                    f"in method '{msig.name}' return type",
                    protocol.loc
                )
            for pname, ptype in msig.params:
                if _contains_self_type(ptype):
                    raise SemanticError(
                        f"@dynamic protocol '{protocol.name}' cannot use Self type "
                        f"in method '{msig.name}' parameter '{pname}'",
                        protocol.loc
                    )

        for field_name, field_type in all_fields:
            if _contains_self_type(field_type):
                raise SemanticError(
                    f"@dynamic protocol '{protocol.name}' cannot use Self type "
                    f"in field '{field_name}'",
                    protocol.loc
                )

    def _qualify_error_return(self, func: TpyFunction, info: FunctionInfo) -> None:
        """Write the qualified `@error_return(E)` name back to the AST, where
        codegen reads it, and require E to be a ReturnException type."""
        if not func.error_return:
            return
        orig_name = func.error_return
        func.error_return = info.error_return_type
        if not is_return_exception(info.error_return_type):
            raise SemanticError(
                f"'{orig_name}' is not a ReturnException type; "
                f"@error_return requires a ReturnException exception",
                func.loc
            )

    _ELEMENT_ACCESS_DUNDERS = ("__getitem__", "__setitem__", "__delitem__")

    @staticmethod
    def _validate_element_access(
        record: TpyRecord,
        methods: dict[str, list[FunctionInfo]],
        method_nodes: dict[str, list[TpyFunction]],
    ) -> None:
        """`element_access=` (docs/NATIVE_INTEROP.md): declared only on a
        subscript dunder variant, and a named twin is a template method of
        the same class taking the variant's arguments, (for a read)
        returning its result, readonly aside, and accepting its receiver: a
        readonly variant's twin is readonly. The twin is stored on the
        variant (`FunctionInfo.unchecked_twin`), the one place it is
        resolved."""
        for name, nodes in method_nodes.items():
            for node, info in zip(nodes, methods[name]):
                access = info.element_access
                if access is None:
                    continue
                where = f"'{record.display_name}.{name}'"
                if name not in TypeRegistrar._ELEMENT_ACCESS_DUNDERS:
                    raise SemanticError(
                        f"element_access= on {where}: only a __getitem__, "
                        f"__setitem__ or __delitem__ variant performs an "
                        f"element access", node.loc or record.loc)
                if access is True:
                    continue
                twin = f"'{record.display_name}.{access}'"
                twins = methods.get(access)
                if not twins:
                    raise SemanticError(
                        f"element_access= on {where} names '{access}', which "
                        f"is not a method of '{record.display_name}'",
                        node.loc or record.loc)
                templates = [t for t, t_node in zip(twins, method_nodes[access])
                             if t_node.cpp_template is not None]
                if not templates:
                    raise SemanticError(
                        f"element_access= on {where} names {twin}, which is "
                        f"not bound by @cpp_template", node.loc or record.loc)
                same_args = [t for t in templates
                             if twin_takes_variant_args(info, t)]
                if not same_args:
                    raise SemanticError(
                        f"element_access= on {where} names {twin}, whose "
                        f"parameters do not match the variant's "
                        f"({', '.join(str(p.type) for p in info.params)})",
                        node.loc or record.loc)
                if name == "__getitem__":
                    same_args = [t for t in same_args
                                 if access_free(t.return_type)
                                 == access_free(info.return_type)]
                    if not same_args:
                        raise SemanticError(
                            f"element_access= on {where} names {twin}, whose "
                            f"result does not match the variant's "
                            f"'{access_free(info.return_type)}'",
                            node.loc or record.loc)
                if info.declared_readonly and not any(t.declared_readonly
                                                      for t in same_args):
                    raise SemanticError(
                        f"element_access= on {where} names {twin}, which "
                        f"does not accept a readonly receiver: "
                        f"{readonly_reason(name, info.readonly_causes)} "
                        f"(declare the twin @readonly)",
                        node.loc or record.loc)
                # A variant with no twin of its own access (a mutable
                # `@auto_readonly` clone beside a `@readonly`-only twin)
                # keeps its checked binding, as does one on a type whose
                # `len()` does not measure its `__len__`
                # (`_keep_measured_twins`, once the bases are known).
                info.unchecked_twin = next(
                    (t for t in same_args
                     if t.declared_readonly == info.declared_readonly
                     and (declared_result_readonly(info)
                          or not declared_result_readonly(t))), None)

    def _keep_measured_twins(self, record_info: RecordInfo) -> None:
        """Drop the element-access twins of `record_info`'s variants when
        `len(x)` does not measure the class's `__len__` -- its own or the
        one it inherits (`get_method_overloads_with_parents`) -- since the
        bounds proof `0 <= i < len(x)` a twin relies on must hold for the
        length the class declares. Such a variant renders its checked
        binding."""
        length = next((m for m in self.ctx.registry
                       .get_method_overloads_with_parents(record_info, "__len__")
                       if not m.params), None)
        if self._len_measures_declared(length):
            return
        for name in self._ELEMENT_ACCESS_DUNDERS:
            for info in record_info.get_method_overloads(name):
                info.unchecked_twin = None

    @staticmethod
    def _len_measures_declared(length: FunctionInfo | None) -> bool:
        """Whether `len(x)` measures the `__len__` variant `length`.
        `len(x)` renders the generic `__len__` dispatch (the runtime's
        overload set), which reaches a declared `__len__` that binds that
        dispatch itself, or a member spelled `__len__` (the dispatch's
        generic overload calls it, with its checks, as is a `__len__` with
        a TPy body). A renamed binding (`@native("size")`) or any other
        template is not what `len(x)` runs. The dispatch is known here only
        as its template: `len`'s own binding is not registered yet when
        the builtin containers are, and sema does not bind `len(x)` to a
        `__len__` (TODO.md "`len(x)` binds its `__len__` in sema"), which
        would let this read the stamped winner instead."""
        if length is None:
            return False
        dispatch = builtin_modules.get_dunder_cpp_template("__len__")
        if length.cpp_template is not None:
            return length.cpp_template == dispatch
        if length.native_function:
            return (length.native_name is not None and dispatch ==
                    f"::{length.native_name.removeprefix('::')}({{self}})")
        return length.native_name in (None, "__len__")

    def _stamp_result_borrows(self, func: TpyFunction, info: FunctionInfo) -> None:
        """The registration-time `return_borrows_from` of a free function:
        what `result=` declares, else the frame / combinator retention."""
        contract = self._resolve_result_contract(func, info)
        if contract is not None and contract.declares_borrow:
            self._stamp_declared_borrow(info, contract)
        elif lends_by_signature(info):
            # As for a method stub (`stub_result_lenders`).
            info.return_borrows_from = stub_result_lenders(
                info, self.ctx.registry)
        elif func.is_stub:
            self._stamp_iterator_retention(func, info)
        else:
            # A frame's retention: whether the body yields is decided on
            # the expanded body.
            self._hold_frame_retention(func, info)
        if contract is not None and contract.adopts:
            info.adopted_params = contract.adopts

    def _resolve_result_contract(self, func: TpyFunction,
                                 info: FunctionInfo) -> '_ResultContract | None':
        """A binding's `result=` map read against its resolved signature:
        the parameter indices (positions in `info.params`, the call's
        argument list; a method's `self` is the receiver, -1) of each
        relation. None when the binding has no `result=`.

        "borrow" names parameters the result IS (or lies inside the storage
        of) -- also an owned leaf the C++ passes by reference (`int`,
        `String`) when the result is an owned value: `std::min` over
        `const BigInt&` hands back one of its arguments; a view result over
        one, or a leaf passed by value, has no storage to borrow. "element"
        names parameters the result is an ELEMENT of, which lend only as a
        container does (`CallAnalyzer._lent_operand_verdict`). "adopts"
        names parameters whose fresh argument the result takes over. A map
        declaring a "borrow" or "element" names every parameter that can
        lend, "none" when the result holds nothing of it, so a binding never
        declares part of what its result borrows; "none" is refused in a map
        declaring neither, where nothing reads it."""
        if func.declared_result is None:
            return None
        where = f"'{func.name}'"
        declared = dict(func.declared_result)
        declares_borrow = any(rel in ("borrow", "element")
                              for rel in declared.values())
        if not declares_borrow:
            # "none" is read only against a declared borrow (an unlisted
            # argument is then not borrowed); elsewhere it would claim a
            # fact nothing checks or uses.
            unread = next((name for name, rel in declared.items()
                           if rel == "none"), None)
            if unread is not None:
                raise SemanticError(
                    f"result= gives '{unread}' \"none\" on {where}, which "
                    f"has no effect unless the map also declares a "
                    f"\"borrow\" or \"element\"", func.loc)
        if declares_borrow:
            if has_body(func):
                raise SemanticError(
                    f"result= declares what the result borrows for a "
                    f"function without a body; {where} has one, and what it "
                    f"returns already says what the result borrows",
                    func.loc)
            if func.is_method:
                self._check_method_borrow_position(func)

        owned_result = info.return_type is not None and is_owned_leaf(info.return_type)

        def lends_owned_leaf(ptype: TpyType) -> bool:
            bare = unwrap_readonly(unwrap_ref_type(ptype))
            return (owned_result and is_owned_leaf(bare)
                    and bare.param_passing() is not ParamPassing.VALUE)

        by_relation: dict[str, set[int]] = {
            "borrow": set(), "element": set(), "adopts": set(), "none": set()}
        for name, rel in declared.items():
            if name == "self" and func.is_method:
                if func.is_staticmethod or func.is_classmethod:
                    kind = "class" if func.is_classmethod else "static"
                    raise SemanticError(
                        f"result= names 'self', which names no parameter of "
                        f"the {kind} method {where}", func.loc)
                if func.is_consuming and rel != "none":
                    raise SemanticError(
                        f"result= names 'self', but {where} consumes its "
                        f"receiver: the receiver is moved into the call, so "
                        f"the result cannot borrow it", func.loc)
                # The receiver is the owning record: it always lends.
                by_relation[rel].add(-1)
                continue
            idx = next((i for i, p in enumerate(info.params)
                        if p.name == name), None)
            if idx is None:
                raise SemanticError(
                    f"result= names '{name}', which is not a parameter of "
                    f"{where}", func.loc)
            ptype = info.params[idx].type
            if rel == "adopts":
                if not param_type_can_lend(ptype, callables=False):
                    raise SemanticError(
                        f"result= names '{name}' \"adopts\", whose type "
                        f"'{ptype}' holds no storage the result could take "
                        f"over", func.loc)
            elif rel != "none" and not (
                    param_type_can_lend(ptype, pointers=True)
                    or rel == "borrow" and lends_owned_leaf(ptype)):
                raise SemanticError(
                    f"result= names '{name}', whose type '{ptype}' holds no "
                    f"storage the result could borrow", func.loc)
            by_relation[rel].add(idx)
        for p in info.params if declares_borrow else ():
            if param_type_can_lend(p.type) and p.name not in declared:
                raise SemanticError(
                    f"result= does not say what the result holds of "
                    f"'{p.name}' ({p.type}); add \"{p.name}\": \"none\" if "
                    f"nothing", func.loc)
        return _ResultContract(
            borrows=frozenset(by_relation["borrow"]),
            elements=frozenset(by_relation["element"]),
            adopts=frozenset(by_relation["adopts"]))

    @staticmethod
    def _stamp_declared_borrow(info: FunctionInfo,
                               contract: '_ResultContract') -> None:
        """Stamp a binding's declared "borrow" / "element" parameters:
        `return_borrows_from` holds every one -- the fact a def body
        returning one of them records, so every provenance consumer reads
        one field whether the callee has a body or not -- and
        `element_borrows_from` the ones the result is an ELEMENT of."""
        info.return_borrows_from = contract.borrows | contract.elements
        info.element_borrows_from = contract.elements
        info.borrow_declared = True

    @staticmethod
    def _declared_arg_effects(
            method: TpyFunction, params: 'list[ParamInfo]',
    ) -> tuple[bool, ElementEffect | None]:
        """`FunctionInfo.native_mutates` / `native_element_effect` from a
        method binding's `args=` map: "writes" on `self` replaces elements
        in place; "compared" / "stored" name the arguments the method
        compares with what it holds or holds from then on."""
        if method.declared_args is None:
            return False, None
        names = {p.name for p in params}
        mutates = False
        effect: ElementEffect | None = None
        for name, eff in method.declared_args:
            if name != "self" and name not in names:
                raise SemanticError(
                    f"args= names '{name}', which is not a parameter of "
                    f"'{method.name}'", method.loc)
            if eff == "writes":
                mutates = True
            else:
                effect = ElementEffect(eff)
        return mutates, effect

    @staticmethod
    def _check_method_borrow_position(func: TpyFunction) -> None:
        """Refuse the declaration on a method reached through syntax of its
        own -- an operator or a property read is not a method call, and
        those call sites do not take the declaration yet."""
        name = func.name
        if name.startswith("__") and name.endswith("__"):
            raise SemanticError(
                f"result= declares a borrow on '{name}': an operator method "
                f"is reached through its own syntax, which does not take the "
                f"declaration yet", func.loc)
        if func.is_property_getter or func.is_property_setter:
            raise SemanticError(
                f"result= declares a borrow on '{name}': a property is "
                f"reached through its own syntax, which does not take the "
                f"declaration yet", func.loc)

    def _stamp_iterator_retention(self, func: TpyFunction, info: FunctionInfo) -> None:
        """Set `return_borrows_from` for a callee whose result keeps its
        reference arguments: a generator or coroutine (its frame), stamped
        at the `expanded` seal (`decide_generator_dependents`), or a
        body-less lazy combinator (`zip`, `enumerate`, `filter`, ...),
        stamped at registration.

        Exact and signature-derived, so a caller whose body is analyzed
        before the generator's still sees the frame's reference captures
        (the auto-move gate would otherwise miss them); finalize unions the
        body-derived facts on top. A combinator has no body to derive the
        fact from at all, and its C++ object keeps its reference-typed
        arguments alive exactly as a frame does: the loop variable a caller
        binds off its result aliases those arguments, so a mutation through
        it has to climb to them.

        Indices are read against the CALL's argument list, so they come from
        the full parameter list -- a `*args` pack is absent from the resolved
        params and would both be missed and shift any keyword-only param
        behind it.
        """
        if (iterator_source_callee(info) if func.is_stub
                else func.is_generator or func.is_async):
            info.return_borrows_from = self.generator_borrow_param_indices(
                [p.type for p in info.params])

    @staticmethod
    def generator_borrow_param_indices(
            param_types: 'list[TpyType]') -> frozenset[int]:
        """Param indices a generator's or coroutine's returned frame borrows:
        the frame stores the params that can lend (`param_type_can_lend`) by
        reference or as views, so the generator object borrows those
        arguments -- except `str` / `bytes`, which the frame captures OWNED
        (is_owned_in_coro_frame; the frame builder routes them to
        FrameCaptureKind.OWNED_COPY), and a callable, which the frame holds by
        value. Signature-derived, so it is exact at registration time --
        callers analyzed before the generator's body still see the right
        facts."""
        return frozenset(
            i for i, ptype in enumerate(param_types) if frame_param_lends(ptype))

    @staticmethod
    @provides(TpyFunction.body_yields)
    def decide_generator(func: TpyFunction, module: str, name: str) -> None:
        """Whether def `func` is a generator, decided once by its one decider
        (`body_contains_yield`) on the body as the last macro left it -- at
        the module's `expanded` seal, or where a def sema builds later is
        made (`synthetic_def`, a generator expression's function). A def
        decided already (a generator expression's function built before
        the seal, which the seal's walk meets again) keeps its answer.
        `module` and `name` (its owners and its own, dot-separated) are
        recorded with the answer (`Compiler.def_names`): the def's owners
        are known only where it is met, and this publish is the one point
        every def passes once."""
        if not is_published(func, TpyFunction.body_yields):
            TpyFunction.body_yields.publish(
                func, body_contains_yield(func.body or []))
            compiler = get_current_compiler()
            if compiler is not None:
                compiler.def_names[func] = (module, name)

    @staticmethod
    def synthetic_def(name: str, body: 'list[TpyStmt]', *, module: str,
                      is_method: bool = False,
                      loc: SourceLocation | None = None,
                      spelled: str | None = None) -> TpyFunction:
        """A def sema or lowering builds to carry statements no written def
        holds (a module's statements, a constant initializer, a field
        default), spelled `<module>.<spelled>` in the fact log (`spelled`
        defaults to `name`; a field default's carrier is named `__init__`
        for the write rules but spelled by its class and field). This sema
        factory is the def's provider: it decides `body_yields` as it
        builds the def, so a carrier lowering builds is decided by sema
        too -- THIR only reads facts."""
        func = TpyFunction(name=name, params=[], return_type=VOID, body=body,
                           is_method=is_method, loc=loc)
        with at_seal(f"{Seal.EXPANDED.label}, synthetic"):
            TypeRegistrar.decide_generator(func, module, spelled or name)
        return func

    def _hold_protocol_return(self, func: TpyFunction,
                              resolved_return: TpyType, message: str | None,
                              loc: SourceLocation | None) -> None:
        """Def `func`, which has a body, declares the protocol return
        `resolved_return`: a generator's (`Iterator[T]`, else refused as a
        generator's return), or refused with `message` (None where any def
        may return it, an `__iter__`'s `Iterator`)."""
        pending = self._generator_pending
        if pending is None or func.is_genexpr:
            # A generator expression's function is decided when sema builds
            # it; every other def registers before the `expanded` seal.
            assert func.is_genexpr, (
                f"'{func.name}' registered after the 'expanded' seal")
            if func.is_generator:
                self._check_generator_def(None, func, resolved_return)
            elif message is not None:
                raise SemanticError(message, loc)
            return
        pending.protocol_returns.append((func, resolved_return, message, loc))

    def _hold_frame_retention(self, func: TpyFunction,
                              info: FunctionInfo) -> None:
        if self._generator_pending is not None:
            self._generator_pending.frame_retention.append(func)
        else:
            self._stamp_iterator_retention(func, info)

    def _hold_overload_impl(self, impl: TpyFunction,
                            stubs: list[TpyFunction], kind: str) -> None:
        assert self._generator_pending is not None, (
            f"overload set '{impl.name}' checked after the 'expanded' seal")
        self._generator_pending.overload_impls.append((impl, stubs, kind))

    def decide_generator_dependents(
            self, sites: 'list[tuple[TpyRecord | None, TpyFunction, str]]',
            anchors: 'IdentityMap[TpyFunction, SourceLocation | None]',
    ) -> None:
        """At the `expanded` seal, once every def of `sites` (the module's,
        nested ones included, each with its record; `anchors`: where a
        nested def with no line of its own is reported) knows whether its expanded body yields: the
        refusals and the facts that follow from it -- a generator's
        position and return (its yield type), the protocol return only a
        generator may declare, a frame's retention, a generator
        `typing.overload` implementation's own return, and the default
        landings a declaration renders unless it builds a frame."""
        pending = self._generator_pending
        assert pending is not None, "generator dependents decided twice"
        self._generator_pending = None
        protocol_returns = IdentityMap(
            (func, (resolved, message, loc))
            for func, resolved, message, loc in pending.protocol_returns)
        for record, func, _owner in sites:
            held = protocol_returns.get(func)
            if func.is_generator:
                self._check_generator_def(
                    record, func, held[0] if held is not None else None,
                    anchors.get(func))
            elif held is not None and held[1] is not None:
                raise SemanticError(held[1], held[2])
        for func in pending.frame_retention:
            if func.is_generator or func.is_async:
                info = body_function_info(self.ctx.registry, func)
                if info is not None:
                    self._stamp_iterator_retention(func, info)
        # A stub's copies: one per stub, or an `@auto_readonly` pair.
        yielding_stubs = IdentitySet(func.overload_stub for _, func, _ in sites
                                     if func.overload_stub is not None
                                     and func.is_generator)
        for impl, stubs, kind in pending.overload_impls:
            if any(stub in yielding_stubs for stub in stubs):
                self._generator_yield_type(impl, kind)
        for declaration, scope_record, held in pending.landings:
            self._publish_rendered_landings(
                self._registered_declaration(declaration, scope_record),
                held)

    def _check_generator_def(self, record: TpyRecord | None,
                             func: TpyFunction,
                             resolved_return: TpyType | None,
                             enclosing: SourceLocation | None = None) -> None:
        """Generator `func` (a method of `record`, else a function): where
        a generator may stand, and its yield type, read off its return as
        registration resolved it. Every refusal points at the def, else
        (a def a macro built with `ast.function`) at its class `record`,
        or at `enclosing` for a nested def (`_stamp_nesting`)."""
        name = func.name
        loc = func.loc or (record.loc if record is not None else enclosing)
        if record is not None:
            if name in ("__init__", "__del__"):
                raise SemanticError(
                    f"'{name}' cannot be a generator method", loc)
            if func.is_staticmethod or func.is_classmethod:
                label = ("@classmethod" if func.is_classmethod
                         else "@staticmethod")
                raise SemanticError(
                    f"{label} method '{name}' cannot be a generator", loc)
        if func.is_async:
            where = (f"async method '{name}' of '{record.name}'"
                     if record is not None else f"async function '{name}'")
            raise SemanticError(
                f"async generators (async def + yield) are not yet "
                f"supported on {where}", loc)
        if func.is_nested_def:
            # A closure that is itself a generator has no frame /
            # registration support (a generator containing a nested def
            # works).
            raise SemanticError(
                f"nested generator functions are not supported (function "
                f"'{name}' contains 'yield'); define the generator at "
                f"module or class level", loc)
        if record is None:
            func.generator_yield_type = self._generator_yield_type(
                func, "function", loc, resolved_return)
            return
        if name in _DYN_ATTR_DUNDERS:
            raise SemanticError(
                f"{name} cannot be a generator (no `yield` in body)", loc)
        func.generator_yield_type = self._generator_yield_type(
            func, "method", loc, resolved_return)
        info = body_method_info(self.ctx.registry.get_record(record.name),
                                func)
        if info is not None:
            # The frame also stores the receiver by reference, but -1 is
            # not stamped yet; the receiver borrow is tracked in BUGS.md.
            # (The receiver write fact reads `return_lends_self_storage`,
            # so a -1 here would keep the receiver from being recorded
            # unwritten.)
            self._stamp_iterator_retention(func, info)

    def _registered_declaration(self, declaration: FunctionInfo,
                                scope_record: str | None) -> FunctionInfo:
        """The registry's FunctionInfo of `declaration`'s body: a method's
        signatures are rebuilt after their defaults are queued (bounds
        attached, macro types promoted), so the queued one may be a stale
        copy."""
        body = declaration.body
        if body is None:
            return declaration
        registry = self.ctx.registry
        found = (body_method_info(registry.get_record(scope_record), body)
                 if scope_record is not None
                 else body_function_info(registry, body))
        return found if found is not None else declaration

    def _publish_rendered_landings(
            self, declaration: FunctionInfo,
            held: list[tuple[TpyExpr, list[IdentityMap]]]) -> None:
        for default, landings in held:
            if declaration.renders_default(default):
                self.ctx.publish_held_landings(landings)

    def _defer_param_defaults(self, info: FunctionInfo,
                              record: TpyRecord | None = None) -> None:
        """Queue the defaults of registered signature `info` for
        `resolve_defaults`. `record` is the class whose body defines a
        method, the first scope a default's names resolve in."""
        copy = (info if info.body is not None
                and info.body.overload_stub is not None else None)
        self._queue_default_site(_DefaultSite(
            [(pi.name, pi.type, pi.default_expr) for pi in info.params],
            record.name if record is not None else None, members_typed=True,
            overload_copy=copy,
            declaration=None if copy is not None else info,
            scope=self.ctx.type_param_levels(self.ctx.global_ns, record,
                                             info.body)))

    def _defer_protocol_defaults(self, protocol: TpyProtocol,
                                 methods: 'list[MethodSignature]') -> None:
        """Queue a protocol's method defaults: judged where the protocol is
        written, for the calls through a protocol-typed receiver that fill
        them, at their parameter's type (a type parameter's judges the value
        alone; `Self` names no type here)."""
        scope = self.ctx.type_param_levels(self.ctx.global_ns, protocol)
        for msig in methods:
            self._queue_default_site(_DefaultSite(
                [(name, t if isinstance(t, TpyType)
                  and not _contains_self_type(t) else None, default)
                 for (name, t), default
                 in zip(msig.params, msig.param_defaults or ())],
                None, members_typed=True, protocol=True, scope=scope))

    def _queue_default_site(self, site: _DefaultSite) -> None:
        """Queue a signature's defaults for `resolve_defaults`, or resolve
        them at once when the drain already ran: a signature registered
        during body analysis (a generator expression's frame function, a
        builder-trace function) would otherwise never be resolved."""
        self._default_sites.append(site)
        compiler = get_current_compiler()
        if site.overload_copy is None and compiler is not None:
            pulls = compiler.default_pulls
            for pname, ptype, default in site.slots:
                if default is not None and default.default_decl is not None \
                        and default.default_decl not in pulls:
                    pulls[default.default_decl] = partial(
                        self._pull_default, default, ptype,
                        scope_record=site.scope_record, noun=site.noun,
                        name=pname, members_typed=site.members_typed,
                        owner=_site_owner(site), record=_field_record(site),
                        scope=site.scope)
        if self._drained_peers is not None:
            self.resolve_defaults(self._drained_peers)

    def _pull_default(self, default: TpyExpr, slot: 'TpyType | None',
                      **kwargs) -> 'JudgedDefault | None':
        """`judge_owner` for a call meeting `default` while the
        declarations are judged, before the drain reached it
        (`judged_now`). The judgment is published once and kept, so it must
        not run inside an analysis that may be dropped (`trial_scope`)."""
        assert self.ctx.trial_depth == 0, (
            f"internal error: the default at {default.loc} is judged "
            f"inside a trial")
        return self.judge_owner(default, slot, **kwargs)

    def map_queued_default_slots(self, fix: Callable[[TpyType], TpyType]) -> None:
        """Rewrite the slot types of the defaults still queued -- an import
        cycle's, judged at its close -- as their declarations' types were."""
        for site in self._default_sites:
            site.slots = [(name, fix(typ) if typ is not None else None, default)
                          for name, typ, default in site.slots]

    def resolve_defaults(self,
                         cycle_peers: frozenset[str] = frozenset(),
                         stage: 'DefaultStage | None' = None) -> None:
        """Judge every queued field and parameter default where it is
        written (`judge_slot`), and check it against each slot it lands in.
        In an import cycle this runs once the last member is finalized, a
        `stage` at a time over every member -- the fields, which own the
        defaults a dataclass `__init__` in any member reads, then the
        parameters, then the overload copies -- and a default reading
        another member's storage (`cycle_peers`) is filled at every call
        (`Compiler.cycle_peer_defaults`)."""
        sites = [site for site in self._default_sites
                 if stage is None or site.stage is stage]
        self._default_sites = [site for site in self._default_sites
                               if stage is not None and site.stage is not stage]
        if stage is None or stage is DefaultStage.COPY:
            self._drained_peers = cycle_peers
        for site in sites:
            # Whether a slot's default renders is settled only once every
            # slot of the site is: a later default pruned from an overload
            # copy or read from a cycle peer takes the earlier ones out of
            # the trailing suffix C++ defaults need. So each slot's landings
            # are held until then.
            held: list[tuple[TpyExpr, list[IdentityMap]]] = []
            for index, (pname, ptype, default) in enumerate(site.slots):
                if default is None:
                    continue
                with self.ctx.default_landings_held() as landings:
                    if site.overload_copy is not None:
                        modules = self._resolve_copy_default(site, index,
                                                             ptype, default)
                    else:
                        modules = self._resolve_slot_default(site, index,
                                                             pname, ptype,
                                                             default)
                judged = judged_of(default)
                if (modules & cycle_peers
                        and not (judged is not None and judged.fresh)):
                    read = default_read(default)
                    owner = (read.class_constant_owner
                             if isinstance(read, TpyFieldAccess) else None)
                    if (site.noun == "field" and owner is not None
                            and _record_module(owner) in cycle_peers):
                        # A parameter's such default is filled at each call;
                        # a field's initializer is declared in the header,
                        # where the peer's class is only forward-declared.
                        raise SemanticError(
                            f"Default field value of '{pname}' reads a "
                            f"constant of '{sorted(modules & cycle_peers)[0]}'"
                            f", which imports this module back; write the "
                            f"value, or assign it in '__init__'",
                            default.loc)
                    require_current_compiler().cycle_peer_defaults.add(default)
                held.append((default, landings))
            if site.noun == "field":
                # Every initializer of the field renders its default.
                for _default, landings in held:
                    self.ctx.publish_held_landings(landings)
                continue
            declaration = (self._registered_copy(site)[0]
                           if site.overload_copy is not None
                           else site.declaration)
            if declaration is None:
                continue
            # A default is spelled where codegen writes the declaration (its
            # header default), and every default of a constructor whose
            # zero-argument constructor delegates to it.
            owner = (self.ctx.registry.get_record(site.scope_record)
                     if site.scope_record is not None else None)
            delegates = (declaration.body is not None
                         and declaration.body.is_initializer
                         and delegating_default_ctor(owner))
            if delegates:
                for _default, landings in held:
                    self.ctx.publish_held_landings(landings)
            elif (self._generator_pending is not None
                  and declaration.runs_user_body):
                # Whether a call builds a frame (which renders no C++
                # default) is decided on the expanded body.
                self._generator_pending.landings.append(
                    (declaration, site.scope_record, held))
            else:
                self._publish_rendered_landings(declaration, held)
        self.type_ops.check_pending_default_forms()

    def _refuse_unfilled_per_call(self, site: _DefaultSite, pname: str,
                                  default: TpyExpr) -> None:
        """Refuse parameter default `default`, computed at each call, where
        a construction or call that is no TPy call would need it: a method
        of a `@native` class, whose C++ declaration is the binding's with
        a default of its own, and a constructor taking `**kw`, whose
        zero-argument C++ constructor has no region to pass."""
        owner = (self.ctx.registry.get_record(site.scope_record)
                 if site.scope_record is not None else None)
        fn = site.declaration or site.overload_copy
        where = (f"'{bare_name(owner.name)}.{fn.name}'"
                 if owner is not None and fn is not None else f"'{pname}'")
        if owner is not None and owner.is_native:
            raise SemanticError(
                f"Parameter '{pname}' of {where} has a default computed at "
                f"each call, which a method of a @native class cannot have "
                f"(the bound code supplies its own defaults); give "
                f"'{pname}' a constant default", default.loc)
        kwargs = (next((p for p in fn.params if p.is_kwargs), None)
                  if fn is not None and fn.initializes_type else None)
        if kwargs is not None:
            raise SemanticError(
                f"Parameter '{pname}' of {where} has a default computed at "
                f"each call, which a constructor taking '**{kwargs.name}' "
                f"cannot have; give '{pname}' a constant default",
                default.loc)

    def _resolve_copy_default(self, site: _DefaultSite, index: int,
                              ptype: 'TpyType | None',
                              default: TpyExpr) -> set[str]:
        """`resolve_default` for the implementation's default at parameter
        `index` of the `typing.overload` copy of `site` (the
        implementation's own site type-checks it), and its verdict at the
        copy's type, as for the same expression passed there
        (`DefaultJudge.takes`): where the type takes it, a call omitting the
        parameter is ranked with it as that written argument
        (`ParamInfo.omitted_arg`, `enriched_literal` where the copy's set
        ranks literals) and the default is landed at the copy's parameter;
        where it does not, the copy has no default there, so such a call
        does not match it and its C++ declaration has none. A parameter
        typed by a type parameter keeps the default and ranks none: its
        type is known only once the call infers it."""
        judged = judged_of(default)
        assert judged is not None, (
            "an overload copy's default is judged at its implementation")
        modules = set(judged.modules)
        assert self.judge is not None
        copy, overloads = self._registered_copy(site)
        param = next(p for p in copy.params if p.default_expr is default)
        at = copy.params.index(param)
        if ptype is None:
            return modules
        if contains_type_param(ptype):
            if judged.type is not None:
                self.judge.land_value(default, callee=copy, index=at)
            return modules
        arg = judged.type
        if arg is None:
            return modules
        if self.judge.takes(default, ptype):
            param.omitted_arg = (enriched_literal(self.ctx, arg, default)
                                 if ranks_literals(overloads) else arg)
            self.judge.land_param(default, ptype, noun="parameter",
                                  name=param.name, callee=copy, index=at)
        else:
            param.default_expr = None
            assert copy.body is not None
            copy.body.defaults = [None if d is default else d
                                  for d in copy.body.defaults]
        return modules

    def _registered_copy(self, site: _DefaultSite
                         ) -> tuple[FunctionInfo, list[FunctionInfo]]:
        """The signature the registry holds for the `typing.overload` copy
        of `site` now, with its set (`_registered`)."""
        assert site.overload_copy is not None
        return self._registered(site, site.overload_copy)

    def _registered(self, site: _DefaultSite, info: FunctionInfo
                    ) -> tuple[FunctionInfo, list[FunctionInfo]]:
        """The signature the registry holds now for `info`, a signature of
        `site`, with its set: a method's is rebuilt by the macro type
        promotion (`SemanticAnalyzer._promote_macro_generated_types`) after
        the site is queued."""
        if info.body is None:
            return info, [info]
        if site.scope_record is None:
            overloads = self.ctx.registry.get_function(info.name) or []
        else:
            record = self.ctx.registry.get_record(site.scope_record)
            if record is None:
                return info, [info]
            overloads = record.methods.get(info.name, [])
        return next((fi for fi in overloads if fi.body is info.body),
                    info), overloads or [info]

    def _resolve_slot_default(self, site: _DefaultSite, index: int,
                              pname: str, ptype: 'TpyType | None',
                              default: TpyExpr) -> set[str]:
        """`judge_owner` for slot `index` of `site`, and the default landed
        at the slot (`DefaultJudge.land_*`): a field's as its storage twin,
        a declaration's parameter as its explicit argument (and, at an
        `@export` function, as the glue's boundary local); a slot no
        declaration renders -- a protocol's, a `typing.overload` stub's or
        implementation's -- is only checked. Returns the modules the
        default's referents live in."""
        judged = self.judge_owner(default, ptype,
                                  scope_record=site.scope_record,
                                  noun=site.noun, name=pname,
                                  members_typed=site.members_typed,
                                  owner=_site_owner(site),
                                  record=_field_record(site),
                                  scope=site.scope)
        judge = self.judge
        assert judge is not None
        if site.protocol and judged.fresh:
            # A protocol method's default is spelled by each conformer's
            # declaration, which a call through the protocol relies on.
            raise SemanticError(
                f"{non_constant_default_message(site.noun)}; a protocol "
                f"method's default is a constant", default.loc)
        if site.noun == "parameter" and judged.fresh:
            self._refuse_unfilled_per_call(site, pname, default)
        modules = set(judged.modules)
        if ptype is None:
            return modules
        if site.noun == "field":
            assert site.record is not None
            if judged.fresh and not default.default_decl.factory:
                raise non_constant_field_default_error(site.record,
                                                       default.loc)
            if generic_slot(ptype):
                judge.land_value(default, record=site.record,
                                 field_name=pname)
            else:
                judge.land_field(default, ptype, record=site.record,
                                 name=pname)
        elif site.declaration is not None:
            callee = self._registered(site, site.declaration)[0]
            if generic_slot(ptype):
                judge.land_value(default, callee=callee, index=index)
            else:
                judge.land_param(default, ptype, noun=site.noun, name=pname,
                                 callee=callee, index=index)
            local = self._glue_local(site, ptype, default)
            if local is not None:
                assert callee.body is not None
                judge.land_glue(default, local, name=pname,
                                owner=callee.body, index=index)
        elif not generic_slot(ptype):
            judge.check_at(default, ptype, f"{site.noun} '{pname}'",
                           unheld=non_constant_default_message(site.noun))
        return modules

    def _glue_local(self, site: _DefaultSite, ptype: TpyType,
                    default: TpyExpr) -> 'TpyType | None':
        """The type of the owned local the CPython glue of an `@export`
        function or an exposed class's method binds parameter default
        `default` to when an argument is omitted
        (`ExtensionGenerator._boundary_default_expr`): an optional's payload
        for a value, the whole optional for `None`; None when the
        declaration has no glue."""
        declaration = site.declaration
        assert declaration is not None
        record = (self.ctx.registry.get_record(site.scope_record)
                  if site.scope_record is not None else None)
        exposed = (record.exposed_to_host if record is not None
                   else declaration.body is not None
                   and declaration.body.exposed_to_host)
        if not exposed:
            return None
        judged = judged_of(default)
        opt = boundary_optional_inner(ptype)
        if opt is None:
            return _boundary_inner(ptype)
        if judged is not None and judged.has_value and judged.value is None:
            return OptionalType(opt)
        return opt

    def judge_slot(self, default: TpyExpr, slot: 'TpyType | None', *,
                   scope_record: str | None, noun: str, name: str,
                   members_typed: bool = True,
                   scope: Namespace | None = None) -> JudgedDefault:
        """The judgment of written default `default` (`judge_owner`),
        checked against a slot of type `slot` no declaration renders (a
        nested def's)."""
        # A nested def runs its defaults when the enclosing body runs,
        # after the module has bound its names.
        judged = self.judge_owner(default, slot, scope_record=scope_record,
                                  noun=noun, name=name,
                                  members_typed=members_typed,
                                  source_order=False, scope=scope)
        if slot is not None and not generic_slot(slot) \
                and judged.type is not None:
            assert self.judge is not None
            self.judge.check_at(default, slot, f"{noun} '{name}'",
                                unheld=non_constant_default_message(noun))
        return judged

    def judge_owner(self, default: TpyExpr, slot: 'TpyType | None', *,
                    scope_record: str | None, noun: str, name: str,
                    members_typed: bool = True,
                    owner: str | None = None,
                    source_order: bool = True,
                    record: TpyRecord | None = None,
                    scope: Namespace | None = None
                    ) -> JudgedDefault:
        """Judge written default `default` once, where it is written, at the
        slot of the declaration that owns it (`slot`; a generic one judges
        the value alone): resolved in its defining scope
        (`resolve_default`), analyzed as the same expression in a constant
        context (`DefaultJudge.analyze`), folded to its constant, and
        published (`DefaultDecl.judged`). A call meeting a default not
        judged yet judges it then (`judged_now`); one whose judgment is
        under way is a default needing itself, refused with the chain of
        owners (`owner`, the function or class declaring it). `record` is
        the class a field default belongs to (None for a parameter's), whose
        refusal names the class's remedy."""
        assert self.judge is not None
        decl = default.default_decl
        assert decl is not None, (
            f"internal error: the default at {default.loc} has no declaration")
        judged = judged_of(default)
        if judged is not None:
            return judged
        compiler = get_current_compiler()
        in_progress = (compiler.defaults_in_progress if compiler is not None
                       else [])
        for k, (d, _o, _l, _m) in enumerate(in_progress):
            if d is decl:
                chain = " -> ".join(o for _d, o, _l, _m in in_progress[k:])
                # Located at the innermost default, whose call meets it.
                at = (compiler.modules.get(in_progress[-1][3])
                      if compiler is not None else None)
                raise SemanticError(
                    f"Default value of {noun} '{name}' of '{owner or name}' "
                    f"needs itself: {chain} -> {owner or name}; pass "
                    f"'{name}' in that call", in_progress[-1][2],
                    filename=(os.path.relpath(at.path) if at is not None
                              and not at.is_entry_point else None))
        in_progress.append((decl, owner or name, default.loc,
                            self.ctx.module_name))
        try:
            return self._judge_owner(default, slot, decl,
                                     scope_record=scope_record, noun=noun,
                                     name=name, members_typed=members_typed,
                                     owner=owner, source_order=source_order,
                                     record=record, scope=scope)
        except SemanticError as e:
            # A part a macro built has no line.
            e.loc = e.loc or decl.loc
            raise
        finally:
            in_progress.pop()

    def _check_binding_order(self, default: TpyExpr,
                             scope_record: str | None, noun: str, name: str,
                             owner: str | None) -> None:
        """Refuse fresh default `default` when a module-level name it reads
        is not bound to what TPy resolved where CPython evaluates the
        default, at its `def` (`SemanticContext.check_head_binding`): bound
        only later (its own class, another class or a `Final` written after
        the def), or rebound in between. CPython raises NameError at the
        def, or reads another binding; one read only in a branch the
        default does not take is refused alike."""
        prefix = (f"Default value of {noun} '{name}'"
                  + (f" of '{owner}'" if owner else ""))
        reads = ConstantReads(frozenset(), default.loc, None, scope_record,
                              default, prefix, default.loc)

        def visit(e: TpyExpr) -> bool:
            if not isinstance(e, TpyName) or is_bound_callee(e):
                return True
            head = default_scope_name(self.ctx, e.name, scope_record, e,
                                      default.loc)
            found = head.module
            if head.holder is not None or found is None:
                return True
            at = head.at
            if home_of(e) is None:
                # It runs at the def, whatever line a name a macro placed
                # here carries.
                at = default.default_decl.loc or at
            head.ctx.check_head_binding(
                dc_replace(reads, at=at), e.name, found,
                head.ctx.global_ns.lookup_local(e.name) is not None,
                prefix=f"{prefix} reads '{e.name}'",
                # Its lines are the home module's.
                runs=("the def" if head.ctx is self.ctx else
                      f"the default in module '{head.ctx.module_name}'"),
                late_note="; CPython raises NameError there")
            return True

        walk_expr_tree(default, visit)

    def _judge_owner(self, default: TpyExpr, slot: 'TpyType | None',
                     decl: DefaultDecl, *, scope_record: str | None,
                     noun: str, name: str, members_typed: bool,
                     owner: str | None, source_order: bool,
                     record: TpyRecord | None,
                     scope: Namespace | None) -> JudgedDefault:
        assert self.judge is not None
        prefilter(default, noun)
        concrete = slot if slot is not None and not generic_slot(slot) else None
        # A member default meets its slot in its own words (its enum named).
        member_slot = (concrete if members_typed
                       and isinstance(default, TpyFieldAccess) else None)
        modules = resolve_default(
            self.ctx, default, member_slot, default.loc,
            scope_record=scope_record, noun=noun,
            compat=self.compat if member_slot is not None else None,
            record=record, scope=scope)
        if (members_typed and slot is not None and concrete is None
                and isinstance(default, TpyFieldAccess)
                and default.enum_member_of is not None):
            # An enum-member default is monomorphic: a type-param slot
            # would emit a `T x = Enum::M` initializer C++ rejects opaquely
            # at instantiation (a literal default, by contrast, is
            # legitimately polymorphic and checked at instantiation).
            raise SemanticError(
                f"an enum-member default requires a concrete enum-typed "
                f"{noun}; {noun} '{name}' has generic type '{slot}'",
                default.loc)
        if concrete is not None:
            self._check_ctor_range(default, concrete, noun, name)
        try:
            judged = self.judge.analyze(
                default, concrete, noun=noun, name=name, loc=default.loc,
                scope_record=scope_record,
                call_refusal=(non_constant_field_default_error(
                    record, default.loc)
                    if noun == "field" and record is not None
                    else SemanticError(non_constant_default_message(noun),
                                       default.loc)))
        except SemanticError:
            member_of = (default.enum_member_of
                         if isinstance(default, TpyFieldAccess) else None)
            info = enum_info_of(member_of) if member_of is not None else None
            if (concrete is None or info is None
                    or enum_default_matches_field(concrete, info)):
                raise
            # The slot refuses the member: said in the enum's words.
            spelled = ".".join(name_path(default.obj) or ())
            raise SemanticError(
                f"Default '{spelled}.{default.field}' has enum type "
                f"'{spelled}', which does not match the declared "
                f"{noun} type '{concrete}'", default.loc) from None
        if (judged.fresh and not decl.factory and source_order
                and noun != "field"):
            self._check_binding_order(default, scope_record, noun, name,
                                      owner)
        judged = dc_replace(judged, modules=frozenset(modules),
                            written=default, generic=concrete is None
                            and slot is not None)
        self.judge.publish(decl, judged)
        return judged

    def _check_ctor_range(self, default: TpyExpr, slot: TpyType,
                          noun: str, name: str) -> None:
        """A fixed-int constructor carries its own range contract:
        `int8(200)` is out of range whatever the slot is, refused in the
        words of the slot's own range check. The class is the one the
        default's callee resolved to (`resolve_default`)."""
        expr = peel_coerce(default)
        if not isinstance(expr, (TpyCall, TpyMethodCall)) or len(expr.args) != 1:
            return
        built = _resolved_ctor_type(self.ctx, expr)
        inner = const_expr_type(expr.args[0])
        if (built is not None and is_fixed_int_type(built)
                and isinstance(inner, IntLiteralType)
                and not self.compat.is_type_compatible(inner, built)):
            self.compat.check_type_compatible(inner, built, f"{noun} '{name}'",
                                              default.loc)

    def _build_function_info(
        self, func: TpyFunction, *,
        declaration: TpyFunction | None = None,
        variant_decl: TpyFunction | None = None,
    ) -> tuple[FunctionInfo, list[tuple[str, TpyType]], TpyType]:
        """The FunctionInfo of free function `func` -- a plain def or one
        variant of an overload set (`variant_decl`) -- with its resolved
        parameter and return types. The one builder: a variant gets every
        fact a plain def does (a generator's yield type, a coroutine's
        `Cancellable` return), so its body is analyzed and emitted alike.
        A `typing.overload` stub only declares a signature of its
        implementation, whose body is checked as a generator, if it is one,
        at the `expanded` seal (`decide_generator_dependents`)."""
        # Allow TypeParamRef in params/return for generic functions
        is_generic = bool(func.type_params)

        # The bounds first: every type the signature spells is checked in
        # them. Propagated back to the AST so get_type_param_bound sees the
        # resolved bounds during body analysis (safe: fresh AST per compile).
        type_param_bounds = self._resolve_type_param_bounds(
            func.type_param_bounds, func.loc, type_params=list(func.type_params))
        if type_param_bounds:
            func.type_param_bounds.update(type_param_bounds)
        bound_scope = declaration_bound_scope(func.type_params, type_param_bounds)

        # Resolve types (sets is_protocol flag correctly for imported protocols)
        resolved_params = []
        for pname, ptype in func.params:
            try:
                resolved_ptype = self.type_ops.validate_type(
                    self.type_ops.resolve_type(ptype),
                    allow_type_param_ref=is_generic, loc=func.loc,
                    allow_pointer_repr_dynamic=True, bound_scope=bound_scope)
            except SemanticError as e:
                raise self.ctx.error(str(e), func)
            if _contains_self_type(resolved_ptype):
                raise SemanticError(
                    f"Self type cannot be used in function parameter '{pname}'. "
                    f"Self is only valid in class or protocol method signatures",
                    func.loc
                )
            resolved_params.append((pname, resolved_ptype))

        # Resolve *args parameter: append as Span[readonly[T]]
        resolved_vararg_type = None
        if func.vararg_name is not None:
            resolved_vararg_type = self.type_ops.resolve_type(func.vararg_type)
            try:
                resolved_vararg_type = self.type_ops.validate_type(
                    resolved_vararg_type, allow_type_param_ref=is_generic,
                    loc=func.loc, bound_scope=bound_scope)
                # The body reads its `*args` as the formed type too.
                func.vararg_type = resolved_vararg_type
            except SemanticError as e:
                raise self.ctx.error(str(e), func)

        resolved_return = self.type_ops.resolve_type(func.return_type)
        try:
            resolved_return = self.type_ops.validate_type(
                resolved_return, allow_type_param_ref=is_generic,
                loc=func.loc, bound_scope=bound_scope)
        except SemanticError as e:
            raise self.ctx.error(str(e), func)

        if _contains_self_type(resolved_return):
            raise SemanticError(
                f"Self type cannot be used as a return type. "
                f"Self is only valid in class or protocol method signatures",
                func.loc
            )

        own_bounds = ref_bounds(type_param_bounds)
        if own_bounds:
            resolved_params = [(n, attach_type_param_bounds(t, own_bounds))
                               for n, t in resolved_params]
            resolved_return = attach_type_param_bounds(resolved_return, own_bounds)
            if resolved_vararg_type is not None:
                resolved_vararg_type = attach_type_param_bounds(
                    resolved_vararg_type, own_bounds)

        # Protocol types cannot be used as return types (but TypeParamRef is OK).
        # Exception: @dynamic protocols can be returned (lifetime-checked in sema).
        # Exception: generator functions return Iterator[T] (codegen emits concrete struct).
        # Exception: @native/@cpp_template stubs (C++ handles the actual return type).
        if is_protocol_type(resolved_return):
            pi = protocol_info_of(resolved_return)
            is_native_stub = is_binding(func)
            if not (pi and pi.is_dynamic) and not is_native_stub:
                message = (
                    f"Protocol type '{resolved_return.name}' cannot be used as a return type. "
                    f"Only @dynamic protocols can be used as return types")
                if not has_body(func):
                    raise SemanticError(message, func.loc)
                self._hold_protocol_return(
                    func, resolved_return,
                    None if iterator_return_needs_no_yield(
                        func, in_record=False)
                    and is_iterator_protocol(resolved_return) else message,
                    func.loc)

        # *args on async def: the await-call lowering for a variadic coroutine
        # factory is not wired -- the vararg pack reaches gen_async's coro
        # emplace path with no argument and miscompiles to opaque C++. Reject
        # at the source rather than at the C++ build.
        if func.is_async and func.vararg_name is not None:
            raise SemanticError(
                "Variadic positional parameters (*args) are not yet supported "
                "on async functions",
                func.loc
            )

        if contains_fn_type(resolved_return):
            raise SemanticError(
                "Fn type is only valid in parameter position. "
                "Use Callable for fields, returns, and locals",
                func.loc
            )

        # Fn is valid as a bare param type but not nested inside Optional/Union
        for pname, ptype in func.params:
            if not is_fn_type(ptype) and contains_fn_type(ptype):
                raise SemanticError(
                    f"Fn type cannot be nested inside another type (Optional, Union, list, etc.). "
                    f"Use Callable for parameter '{pname}' instead",
                    func.loc
                )


        fi_linkage = _LINKAGE_MAP[func.linkage.name]

        func_defaults = func.defaults if func.defaults else []
        param_infos = []
        kw_start = func.keyword_only_start
        for i, (n, t) in enumerate(resolved_params):
            is_kwonly = kw_start is not None and i >= kw_start
            # Insert *args param before keyword-only params
            if is_kwonly and func.vararg_name is not None and resolved_vararg_type is not None and i == kw_start:
                span_type = _vararg_span_type(resolved_vararg_type)
                param_infos.append(ParamInfo(func.vararg_name, span_type, is_variadic=True))
            param_infos.append(ParamInfo(n, t,
                      default_expr=func_defaults[i] if i < len(func_defaults) else None,
                      keyword_only=is_kwonly,
                      positional_only=i < func.num_posonly_params))
        # *args with no keyword-only params: append at end
        if func.vararg_name is not None and resolved_vararg_type is not None and (kw_start is None or kw_start >= len(resolved_params)):
            span_type = _vararg_span_type(resolved_vararg_type)
            param_infos.append(ParamInfo(func.vararg_name, span_type, is_variadic=True))

        # **kwargs: Unpack[TypedDict] -- append as TypedDict param at end
        resolved_kwarg_type = None
        if func.kwarg_name is not None and func.kwarg_type is not None:
            resolved_kwarg_type = self.type_ops.check_spelled_type(
                self.type_ops.resolve_type(func.kwarg_type), func.loc,
                bound_scope)
            # Validate no field name conflicts with a parameter a keyword
            # can bind: a positional-only or `*args` one's name is a
            # field's (PEP 692).
            if isinstance(resolved_kwarg_type, NominalType):
                td_record = self.ctx.registry.get_record_for_type(resolved_kwarg_type)
                if td_record is not None:
                    param_names = {p.name for p in param_infos
                                   if not p.positional_only
                                   and not p.is_variadic}
                    for fld in td_record.fields:
                        if fld.name in param_names:
                            raise SemanticError(
                                f"TypedDict field '{fld.name}' conflicts with "
                                f"parameter '{fld.name}' on '{func.name}'",
                                func.loc,
                            )
            param_infos.append(ParamInfo(func.kwarg_name, resolved_kwarg_type,
                                         is_kwargs=True))

        # async def f() -> T: callers see Cancellable[T] (mirrors how
        # generators surface as Iterator[T]). The user's T stays on the
        # AST node (`func.return_type` at line 2531 below) so codegen and
        # the body-return checker keep seeing T; the FunctionInfo carries
        # Cancellable[T] so structural matching at call sites
        # (`create_task(f())`, `wait_for(f())`, etc.) honors the
        # cancellability that gen_async.py auto-emits on every coro
        # frame. Awaitable-only consumers (`await`, `async for`,
        # `async with`) still match via Cancellable's `__poll__` member.
        if func.is_async:
            # `async def f() -> None` resolves the function return type
            # to VoidType (top-level return-shape), but Cancellable[T] is
            # a type-arg position where None lowers to NoneType. Convert
            # at the boundary so `t: Task[None] = create_task(f())` matches.
            inner = NONE if isinstance(resolved_return, VoidType) else resolved_return
            fi_return_type = make_cancellable(inner)
        else:
            fi_return_type = resolved_return
        info = FunctionInfo(
            name=func.name,
            declaration=declaration,
            # A typing.overload stub only declares one signature of the
            # trailing implementation.
            body=func,
            params=param_infos,
            return_type=fi_return_type,
            async_inner_return=resolved_return if func.is_async else None,
            is_noalloc=func.is_noalloc,
            declared_readonly=func.declared_readonly or func.is_pure,
            is_pure=func.is_pure,
            is_transient=func.is_transient,
            checks_signals=func.checks_signals,
            is_async=func.is_async,
            send_override=func.send_override,
            sync_override=func.sync_override,
            _linkage=fi_linkage,
            decorated_linkage=func.decorated_linkage,
            _native_name=func.native_name,
            native_cpp_return_type=func.native_cpp_return_type,
            cpp_template=func.cpp_template,
            value_ptr_coercion=func.value_ptr_coercion,
            type_params=func.type_params,
            type_param_bounds=type_param_bounds,
            type_param_defaults=func.type_param_defaults,
            is_builtin_function=bool(func.builtin_function_key),
            special_handling=bool(func.builtin_function_key),
            error_return_type=(qualify_exception_name(func.error_return, self.ctx.registry,
                                                      self.ctx.module_name)
                               if func.error_return else None),
            qualified_name=(func.builtin_function_key
                            if func.builtin_function_key
                            else f"{self.ctx.module_name}.{func.name}"),
            kwarg_name=func.kwarg_name,
            # Stamp the defining module so cross-module mutation
            # propagation can gate ownership precisely. Opaque /
            # builtin FIs leave this None so the gate excludes them.
            originating_module=(None if func.builtin_function_key
                                else self.ctx.module_name),
            variant_decl=variant_decl,
            _emits_cpp_defaults=emits_cpp_defaults(func),
        )
        self._defer_param_defaults(info)
        self._stamp_result_borrows(func, info)

        self._qualify_error_return(func, info)
        return info, resolved_params, resolved_return

    def register_function(self, func: TpyFunction, *, unique_declaration: bool = False) -> None:
        """Register a function."""
        info, resolved_params, resolved_return = self._build_function_info(
            func, declaration=func if unique_declaration else None)
        fi_linkage = info.linkage

        # Check for duplicate extern symbol names (a template names none)
        if ((is_binding(func) or func.is_export)
                and call_spelling(func).kind is not CallSpellingKind.TEMPLATE):
            symbol = func.native_name or func.name
            if symbol in self.ctx.extern_symbols:
                prev = self.ctx.extern_symbols[symbol]
                raise self.ctx.error(
                    f"Duplicate extern symbol '{symbol}' "
                    f"(already declared by '{prev}')",
                    func
                )
            self.ctx.extern_symbols[symbol] = func.name

        # C-linkage signatures are emitted verbatim into an `extern "C"`
        # declaration, so every type in them has to be one a C caller can
        # spell. Outside the allow-list the emit is either ill-formed C++
        # or -- worse -- compiles to a signature no C caller can call.
        if fi_linkage in (FunctionLinkage.NATIVE_C, FunctionLinkage.EXPORT_C):
            for pname, ptype in resolved_params:
                if not is_c_abi_allowed(ptype):
                    raise self.ctx.error(
                        f"parameter '{pname}': type '{ptype}' "
                        f"{C_ABI_TYPE_ERROR}; {c_abi_type_hint(ptype)}",
                        func
                    )
            if func.vararg_name is not None:
                raise self.ctx.error(
                    f"'*{func.vararg_name}': variadic parameters are not "
                    f"supported on a C-linkage function",
                    func
                )
            if not is_c_abi_allowed(resolved_return, is_return=True):
                raise self.ctx.error(
                    f"return type '{resolved_return}' {C_ABI_TYPE_ERROR}; "
                    f"{c_abi_type_hint(resolved_return)}",
                    func
                )

        # If the Compiler pre-populated a skeleton FunctionInfo for
        # `func.name` (so cycle peers' bind_imports could find it
        # before our sub-phase 3 ran), mutate the skeleton in place
        # and use it instead of `info`. Peer registries that captured
        # the skeleton via `_register_user_module_import` see the
        # freshly-finalized fields without a post-hoc resync.
        decl_exports = self.ctx.module_decl_exports
        if decl_exports is not None:
            existing = decl_exports.functions.get(func.name)
            if existing and len(existing) == 1:
                info = _adopt_skeleton(existing[0], info)

        self.ctx.registry.register_function(info)
        self.ctx.global_ns.bind_function(info)
        # Per-module attribute table (Phase 1). Use the registry's list
        # so binding.info shares identity with the freshly-registered
        # one (which `_extract_declaration_exports` will copy into
        # `compiled.exports.functions`).
        install_binding(
            self.ctx.module_attributes, info.name,
            SymbolKind.FUNCTION,
            self.ctx.registry.get_function(info.name),
        )

        # Propagate resolved types back to AST (matches register_record and
        # register_overload_group). For non-stub functions, _analyze_function
        # will re-resolve and wrap with make_ref. For stubs, this is the only
        # site that substitutes parser-level placeholders (imported enums,
        # user records) with qname-bearing types the codegen expects.
        func.params = list(resolved_params)
        func.return_type = resolved_return

    def pair_overload_stubs(
        self, defs: list[TpyFunction], prefix: str = "",
    ) -> tuple[list[tuple[TpyFunction, list[TpyFunction]]],
               dict[str, list[TpyFunction]]]:
        """Pair a def list's `@overload` stubs with their implementations
        (free functions or a record's methods): every non-stub def in
        source order with the stubs it implements -- a name's pending stubs
        go to the FIRST following non-stub, an `@auto_readonly`
        implementation's mutable clone; [] for none -- and the `@dispatch`
        sets, which have no implementation. Checks each group's decorator
        form; ``prefix`` qualifies the names in its diagnostics."""
        paired, pending_stubs = pair_overload_stubs(defs)
        for func, stubs in paired:
            if stubs:
                self.require_overload_form(stubs, prefix + func.name,
                                           impl=func)
        for name, stubs in pending_stubs.items():
            self.require_overload_form(stubs, prefix + name, impl=None)
        return paired, pending_stubs

    def copy_overload_sets(self, defs: list[TpyFunction],
                           record: TpyRecord | None = None,
                           ) -> list[TpyFunction]:
        """`defs` (a module's free functions, or `record`'s methods) with
        each `typing.overload` set -- its stubs and their implementation --
        replaced, at the implementation's place, by its copies: one
        `@dispatch` variant per stub (`copy_overload_implementation`). A
        free set's stubs are checked against the implementation here; a
        record's once its `Self` resolves (`_validate_method_overload_groups`).
        The implementation's defaults a short stub omits are resolved where
        the implementation is written."""
        prefix = f"{record.name}." if record is not None else ""
        paired, _ = self.pair_overload_stubs(defs, prefix)
        copies: dict[int, list[TpyFunction]] = {}
        for impl, stubs in paired:
            if not stubs or not stubs[0].is_typing_overload_stub:
                continue
            if record is None:
                self.validate_overload_signatures(impl, stubs, impl.name)
            else:
                self.ctx.overload_signature_sets.setdefault(
                    record, []).append((impl, stubs))
            self._defer_overload_defaults(impl, stubs, record)
            self._check_overload_impl_signature(impl, record)
            copies[id(impl)] = copy_overload_implementation(impl, stubs)
        if not copies:
            return defs
        out: list[TpyFunction] = []
        for func in defs:
            if func.is_typing_overload_stub:
                continue
            out.extend(copies.get(id(func), [func]))
        return out

    def _check_overload_impl_signature(self, impl: TpyFunction,
                                       record: TpyRecord | None) -> None:
        """The implementation's own annotations are replaced by its copies'
        stub signatures, so nothing renders them; they are still spelled
        types, so their bounds are checked in the implementation's scope."""
        enclosing = record.type_param_bounds if record is not None else None
        bounds = self._resolve_type_param_bounds(
            impl.type_param_bounds, impl.loc, type_params=list(impl.type_params),
            enclosing=enclosing)
        scope = declaration_bound_scope(impl.type_params, bounds, enclosing)
        spelled = [t for _, t in impl.params]
        spelled += [t for t in (impl.vararg_type, impl.kwarg_type, impl.return_type)
                    if t is not None]
        for t in spelled:
            self.type_ops.check_spelled_type(self.type_ops.resolve_type(t),
                                             impl.loc, scope)

    def _defer_overload_defaults(self, impl: TpyFunction,
                                 stubs: list[TpyFunction],
                                 record: TpyRecord | None) -> None:
        """Queue the defaults no copy registers as its own, each checked
        where its def is written: a stub's, against the stub's parameter;
        the implementation's, which the omitted-parameter locals read,
        against the implementation's."""
        holder = record.name if record is not None else None

        def slot(fn: TpyFunction, i: int
                 ) -> 'tuple[str, TpyType | None, TpyExpr] | None':
            defaults = fn.defaults or []
            default = defaults[i] if i < len(defaults) else None
            if default is None:
                return None
            pname, ptype = fn.params[i]
            try:
                resolved: 'TpyType | None' = self.type_ops.resolve_type(ptype)
            except SemanticError:
                resolved = None  # a bad annotation is reported by its own pass
            if resolved is not None and _contains_self_type(resolved):
                resolved = None
            return (pname, resolved, default)

        for fn in (*stubs, impl):
            slots = [x for i in range(len(fn.params))
                     if (x := slot(fn, i)) is not None]
            if slots:
                self._queue_default_site(_DefaultSite(
                    slots, holder, members_typed=fn is not impl,
                    scope=self.ctx.type_param_levels(self.ctx.global_ns,
                                                     record, fn)))

    def _refuse_constructor_set(self, record: TpyRecord) -> None:
        """A construction names what it builds, so a class takes one
        `__init__` with a TPy body: an `__init__` written in set form -- a
        `@dispatch` variant or a `typing.overload` stub, a lone one
        included -- is refused at the first such def. A set whose every
        variant (the `@dispatch` variants, or the implementation the stubs
        declare) is a binding stays: C++ chooses among the bound
        constructors. An `auto_readonly` / `auto_own` clone is the
        expansion of one source def, not a variant."""
        inits = [m for m in record.methods
                 if m.name == INIT_METHOD and m.is_written_def]
        first = next((m for m in inits if m.is_overload_stub), None)
        if first is None:
            return
        if all(not has_body(m) for m in inits
               if not m.is_typing_overload_stub):
            return
        name = f"'{record.display_name}.__init__'"
        if first.is_typing_overload_stub:
            msg = (f"{name} cannot be @overload: a class takes one "
                   f"__init__ -- drop the @overload stubs and keep the "
                   f"implementation (its parameters are the "
                   f"constructor's), or use a @classmethod factory")
        else:
            msg = (f"{name} cannot be @dispatch: a class takes one "
                   f"__init__ -- use a union parameter, parameter "
                   f"defaults, or a @classmethod factory")
        raise SemanticError(msg, first.loc or record.loc)

    def _validate_method_overload_groups(self, record: TpyRecord) -> None:
        saved_type_params = self.ctx.record_ctx.type_params
        # Resolved as body sema resolves them, under the record's type params.
        self.ctx.record_ctx.type_params = record.type_params or None
        try:
            self_type = receiver_self_type(record, self.ctx.registry)

            def as_declared(fn: TpyFunction) -> TpyFunction:
                # The pair is checked as the copies declare it: `Self` as
                # the class, an `auto_readonly[T]` marker as its `T`.
                return fresh_def(fn, params=[
                    (n, strip_auto_readonly(
                        self.type_ops.substitute_self(t, self_type)))
                    for n, t in fn.params],
                    return_type=strip_auto_readonly(self.type_ops.substitute_self(
                        fn.return_type, self_type)))
            for impl, stubs in self.ctx.overload_signature_sets.get(
                    record, ()):
                self.validate_overload_signatures(
                    as_declared(impl), [as_declared(s) for s in stubs],
                    f"{record.name}.{impl.name}",
                    enclosing_bounds=record.type_param_bounds,
                    source_stubs=stubs, kind="method")
        finally:
            self.ctx.record_ctx.type_params = saved_type_params

    def validate_overload_signatures(
        self, impl: TpyFunction, stubs: list[TpyFunction], display_name: str,
        enclosing_bounds: dict[str, TpyType] | None = None,
        source_stubs: list[TpyFunction] | None = None, kind: str = "function",
    ) -> None:
        """Shared @overload stub validation (functions + methods). `stubs`
        may be copies of the written stubs `source_stubs` (a method's, with
        `Self` substituted).

        Rules:
        - Stub arity must be <= impl arity. When shorter, every missing trailing
          impl param must have a default.
        - Stub params must prefix-match impl params by name; stub types must be
          compatible with impl types at each shared position (exact match or
          LiteralType over the impl base for non-unions; subset of members for
          unions).
        - When any stub has fewer params than the impl, the impl may not use
          keyword-only params, *args, or **kwargs.
        - Union-typed impl params: stubs that include the param must only
          reference members of the union; when every stub includes the param,
          all members must be covered.
        """
        # The copies declare the stubs' returns; a generator
        # implementation's own must still be a generator's, checked once
        # the copies' bodies are expanded.
        self._hold_overload_impl(
            impl, source_stubs if source_stubs is not None else stubs, kind)
        impl_defaults = impl.defaults if impl.defaults else []
        has_short_arity = any(len(s.params) < len(impl.params) for s in stubs)
        if has_short_arity:
            if impl.keyword_only_start is not None:
                raise SemanticError(
                    f"@overload implementation '{display_name}' cannot have "
                    f"keyword-only parameters when stubs have different arities",
                    impl.loc,
                )
            if impl.vararg_name is not None:
                raise SemanticError(
                    f"@overload implementation '{display_name}' cannot have "
                    f"*args when stubs have different arities",
                    impl.loc,
                )
            if impl.kwarg_name is not None:
                raise SemanticError(
                    f"@overload implementation '{display_name}' cannot have "
                    f"**kwargs when stubs have different arities",
                    impl.loc,
                )

        for stub in stubs:
            if len(stub.params) > len(impl.params):
                raise SemanticError(
                    f"@overload stub for '{display_name}' has "
                    f"{len(stub.params)} parameter(s), more than the "
                    f"implementation's {len(impl.params)}",
                    stub.loc,
                )
            if len(stub.params) < len(impl.params):
                for i in range(len(stub.params), len(impl.params)):
                    impl_pname = impl.params[i][0]
                    has_default = (i < len(impl_defaults)
                                   and impl_defaults[i] is not None)
                    if not has_default:
                        raise SemanticError(
                            f"@overload stub for '{display_name}' omits "
                            f"parameter '{impl_pname}', but the implementation "
                            f"has no default value for it",
                            stub.loc,
                        )
            for (impl_pname, _), (stub_pname, _) in zip(impl.params, stub.params):
                if impl_pname != stub_pname:
                    raise SemanticError(
                        f"@overload stub parameter '{stub_pname}' does not match "
                        f"implementation parameter '{impl_pname}'",
                        stub.loc,
                    )

        for param_idx, (pname, ptype) in enumerate(impl.params):
            # A copy takes its stub's parameter as the stub declares it
            # (`copy_overload_implementation`), its access included, and its
            # body is checked against it: the stub and the implementation
            # agree on the core (`param_access_core`), as `@readonly` stubs
            # over a bare implementation do.
            spelled = self.type_ops.resolve_type(ptype)
            resolved = param_access_core(spelled)
            param_stubs = [s for s in stubs if param_idx < len(s.params)]
            if not param_stubs:
                # Every stub skips this param; impl default covers all call sites.
                continue
            self._require_readonly_stub_params(
                impl, param_stubs, pname, spelled,
                lambda stub, i=param_idx: stub.params[i][1], enclosing_bounds)
            if isinstance(resolved, OptionalType):
                inner_covered = False
                none_covered = False
                for stub in param_stubs:
                    stub_spelled = self.type_ops.resolve_type(stub.params[param_idx][1])
                    stub_ptype = param_access_core(stub_spelled)
                    if stub_ptype == resolved:
                        inner_covered = True
                        none_covered = True
                        continue
                    if stub_ptype == resolved.inner:
                        inner_covered = True
                        continue
                    if is_void_like_type(stub_ptype):
                        # `None` as a type annotation parses to VoidType; a
                        # `None` literal's type is NoneType -- both mean "None".
                        none_covered = True
                        continue
                    if (isinstance(stub_ptype, LiteralType)
                            and literal_member(stub_ptype, (resolved.inner,))
                            is not None):
                        inner_covered = True
                        continue
                    raise SemanticError(
                        f"@overload stub type '{stub_spelled}' for parameter '{pname}' "
                        f"is not compatible with implementation type '{spelled}'",
                        stub.loc,
                    )
                # Exhaustiveness only when every stub includes this param; when
                # some stubs skip it the impl default covers the missing path.
                if len(param_stubs) == len(stubs):
                    missing_parts = []
                    if not inner_covered:
                        missing_parts.append(str(resolved.inner))
                    if not none_covered:
                        missing_parts.append("None")
                    if missing_parts:
                        raise SemanticError(
                            f"@overload stubs for '{display_name}' don't cover "
                            f"all variants of parameter '{pname}': missing "
                            f"{', '.join(missing_parts)}",
                            impl.loc,
                        )
                continue
            if not isinstance(resolved, UnionType):
                for stub in param_stubs:
                    stub_spelled = self.type_ops.resolve_type(stub.params[param_idx][1])
                    stub_ptype = param_access_core(stub_spelled)
                    if stub_ptype != resolved:
                        if (isinstance(stub_ptype, LiteralType)
                                and literal_member(stub_ptype, (resolved,))
                                is not None):
                            continue
                        raise SemanticError(
                            f"@overload stub type '{stub_spelled}' for parameter '{pname}' "
                            f"does not match implementation type '{spelled}'",
                            stub.loc,
                        )
                continue
            covered: set[TpyType] = set()
            for stub in param_stubs:
                stub_ptype = param_access_core(
                    self.type_ops.resolve_type(stub.params[param_idx][1]))
                if isinstance(stub_ptype, UnionType):
                    stub_members = set(stub_ptype.members)
                else:
                    stub_members = {stub_ptype}
                # A `Literal` stub narrows the member of its kind.
                stub_members = {
                    (literal_member(m, tuple(resolved.members)) or m)
                    if isinstance(m, LiteralType) else m
                    for m in stub_members}
                extra = [m for m in stub_members if m not in resolved.members]
                if extra:
                    extra_names = ", ".join(str(m) for m in extra)
                    raise SemanticError(
                        f"@overload stub type for parameter '{pname}' includes "
                        f"{extra_names} which is not in the implementation's "
                        f"union type '{resolved}'",
                        stub.loc,
                    )
                covered.update(stub_members)
            # Only require full union coverage when every stub includes the param.
            # If some stubs skip it, the impl default handles those call sites.
            if len(param_stubs) == len(stubs):
                missing = [m for m in resolved.members if m not in covered]
                if missing:
                    missing_names = ", ".join(str(m) for m in missing)
                    raise SemanticError(
                        f"@overload stubs for '{display_name}' don't cover all "
                        f"variants of parameter '{pname}': missing {missing_names}",
                        impl.loc,
                    )
        # A stub cannot carry `*args`, so its copy has no pack to check.
        if impl.kwarg_type is not None:
            self._require_readonly_stub_params(
                impl, stubs, f"**{impl.kwarg_name}",
                self.type_ops.resolve_type(impl.kwarg_type),
                lambda stub: stub.kwarg_type, enclosing_bounds)

    def _require_readonly_stub_params(
        self, impl: TpyFunction, param_stubs: list[TpyFunction], pname: str,
        spelled: TpyType, stub_type: Callable[[TpyFunction], TpyType | None],
        enclosing_bounds: dict[str, TpyType] | None,
    ) -> None:
        """A copy takes its stub's declaration, so an implementation
        parameter readonly by declaration (either spelling) is readonly on
        every stub declaring it: otherwise the copy would bind the parameter
        writable. A stub parameter readonly protects nothing in (a value,
        `None`, a `Literal`) already is what `readonly` makes it; that is
        judged at the stub, under the stub's own bounds, once every member
        of the import component has registered its declarations. Checking
        the body against the implementation's own declaration instead is
        BUGS.md#overload-impl-readonly-unchecked. `stub_type` reads the
        parameter off a stub, None where the stub does not declare it."""
        if not declared_param(spelled, impl.declares_whole_readonly).readonly:
            return
        for stub in param_stubs:
            declared = stub_type(stub)
            if declared is None:
                continue
            stub_spelled = self.type_ops.resolve_type(declared)
            if declared_param(stub_spelled,
                              stub.declares_whole_readonly).readonly:
                continue
            # Resolved only: the stub's copy registers and checks its bounds.
            own = {n: self.type_ops.resolve_type(b)
                   for n, b in stub.type_param_bounds.items()}
            scope = declaration_bound_scope(stub.type_params, own,
                                            enclosing_bounds)

            def judge(stub: TpyFunction = stub,
                      stub_spelled: TpyType = stub_spelled,
                      scope: 'BoundScope' = scope) -> None:
                self._require_unwritten_stub_param(
                    stub, stub_spelled, scope, pname)
            # The stub may name a record of an import-cycle peer, whose
            # value-ness is settled only once every member is registered.
            self.ctx.when_declarations_settled(judge)

    def _require_unwritten_stub_param(
        self, stub: TpyFunction, spelled: TpyType,
        scope: 'BoundScope', pname: str,
    ) -> None:
        """`_require_readonly_stub_params`'s verdict on a plain stub
        parameter: it is refused unless readonly protects nothing in it or
        it is a value by declaration -- annotated `ValueType`, or a type
        parameter whose own bound in `scope` is `ValueType` itself -- judged
        part by part through a tuple, Optional or union. A bound
        reaching `ValueType` only through another type parameter (`U: T`),
        a protocol inheriting `ValueType` or a value class is no such
        declaration: a reference subclass of a value class may satisfy it
        (BUGS.md#overload-impl-readonly-unchecked)."""
        values = {n: b for n, bounds in scope.items() for b in bounds
                  if is_value_type_bound(b)}
        judged = declared_param(
            attach_type_param_bounds(
                without_type_param_bounds(spelled), values),
            stub.declares_whole_readonly)
        if not (judged.readonly or param_readonly_as_declared(
                judged.core, is_value_type_bound)):
            raise SemanticError(
                f"@overload stub parameter '{pname}' is not readonly, "
                f"but the implementation declares it readonly; declare "
                f"it readonly on the stub too",
                stub.loc,
            )

    @staticmethod
    def require_overload_form(
        stubs: list[TpyFunction], display_name: str, impl: TpyFunction | None,
    ) -> None:
        """Check a same-named group against its decorator's contract.

        The parser already validated each def alone (a @overload stub is
        bodyless, a @dispatch variant is self-contained); the group-level
        half is that the two decorators never mix under one name, that a
        @overload set ends in an implementation, and that a @dispatch set
        does not.
        """
        form = stubs[0].overload_form
        for stub in stubs[1:]:
            if stub.overload_form is not form:
                raise SemanticError(
                    f"'{display_name}' mixes @overload and @dispatch; a name "
                    f"is either a set of @overload stubs with one trailing "
                    f"implementation or a set of @dispatch variants",
                    stub.loc,
                )
        if form is OverloadForm.OVERLOAD and impl is None:
            raise SemanticError(
                f"@overload stubs for '{display_name}' have no implementation; "
                f"add a trailing `def {stubs[0].name}` without @overload, or "
                f"use @dispatch for variants that are their own implementation",
                stubs[0].loc,
            )
        if form is OverloadForm.DISPATCH and impl is not None:
            raise SemanticError(
                f"@dispatch variants of '{display_name}' cannot be followed by "
                f"a trailing implementation: each variant is its own "
                f"implementation; use @overload stubs if one implementation "
                f"serves every signature",
                impl.loc,
            )

    def register_overload_group(self, stubs: list[TpyFunction],
                                module_function_names: 'frozenset[str]',
                                ) -> None:
        """Register the variants of a `@dispatch` set (a `typing.overload`
        set's copies among them) as a single overloaded function binding.

        Each variant is resolved and validated. All are bound together so
        call-site resolution can pick the best match.
        """
        infos: list[FunctionInfo] = []
        for func in stubs:
            info, resolved_params, resolved_return = self._build_function_info(
                func, variant_decl=func)
            # Propagate resolved types back to AST (matches register_record behavior)
            func.params = list(resolved_params)
            func.return_type = resolved_return
            infos.append(info)

        if infos:
            self._reject_same_param_overloads(infos, stubs)
            name_overload_variants([
                info for info, func in zip(infos, stubs)
                if _emits_own_variant(func)], module_function_names)
            # Adopt the pre-populated skeleton list (if any) by mutating
            # it in place. Cycle peers' bind_imports may have captured a
            # reference to that single-element placeholder list before
            # this overload group ran; mutating its contents here
            # propagates the freshly-finalized FunctionInfos to those
            # captured references. Without this the peer's analyzer
            # registry stays bound to an empty FI and overload
            # resolution at peer call sites picks the placeholder.
            decl_exports = self.ctx.module_decl_exports
            if decl_exports is not None:
                skeleton_list = decl_exports.functions.get(infos[0].name)
                if skeleton_list is not None:
                    skeleton_list.clear()
                    skeleton_list.extend(infos)
                    infos = skeleton_list
            self.ctx.registry.register_function_group(infos[0].name, infos)
            self.ctx.global_ns.bind(NameBinding(
                kind=BindingKind.FUNCTION,
                name=infos[0].name,
                func_infos=infos,
            ))
            install_binding(
                self.ctx.module_attributes, infos[0].name,
                SymbolKind.FUNCTION,
                self.ctx.registry.get_function(infos[0].name),
            )

    def _reject_same_param_overloads(
        self,
        infos: list[FunctionInfo],
        nodes: list[TpyFunction] | None,
        is_method: bool = False,
    ) -> None:
        """Reject overload sets where two members have identical
        positional + keyword-only parameter types.

        The C++ realization mangles the function by parameter shape, not
        return type, so two overloads with the same parameter signature
        produce an "ambiguating new declaration" linker error. Catch
        this at sema with a pointed diagnostic instead of letting the
        C++ compiler complain.

        For methods, two overloads that share param types but differ in
        ``is_readonly`` or ``is_consuming`` are legitimate const-qualified
        variants (auto_readonly / auto_own) -- C++ emits them with ``&``
        / ``const &`` / ``&&`` qualifiers and there's no ambiguity. The
        check skips those.
        """
        seen: dict[tuple, int] = {}
        for i, info in enumerate(infos):
            # A method's variants all keep a plain-name member, so two
            # whose C++ parameters coincide (`str` / `StrView`, both
            # `std::string_view`) clash there as identical types would.
            cpp_form = is_method and not is_binding(info)
            # A parameter's own top-level access is not part of its identity:
            # `p: readonly[P]` declares what `@readonly` makes of `p: P`, so
            # variants differing only in parameter-level access are one
            # signature, refused like the `@readonly` pair; nested access
            # (`Ptr[readonly[P]]`) stays.
            cores = [param_access_core(p.type) for p in info.params]
            key_parts: list = [
                (_cpp_param_key(core) if cpp_form else core, p.keyword_only)
                for p, core in zip(info.params, cores)
                if not p.is_variadic
            ]
            if is_method:
                key_parts.append(info.declared_readonly)
                key_parts.append(info.is_consuming)
            if is_binding(info):
                # No C++ declaration is emitted for a binding, so two that
                # differ only in a type parameter's bound (`T: ComparableValue`
                # vs `T: ComparableRef`) cannot clash; the bound picks one.
                key_parts.append(tuple(sorted(
                    (name, str(bound))
                    for name, bound in (info.type_param_bounds or {}).items())))
            key = tuple(key_parts)
            prev = seen.get(key)
            if prev is not None:
                params_str = ", ".join(str(core) for p, core in zip(info.params, cores)
                                       if not p.is_variadic)
                node = nodes[i] if nodes and i < len(nodes) else None
                prev_loc_hint = ""
                if nodes and prev < len(nodes):
                    prev_node = nodes[prev]
                    prev_loc = self.ctx._resolve_loc(prev_node)
                    if prev_loc is not None:
                        prev_loc_hint = f" (first defined at line {prev_loc.line})"
                decorator = nodes[0].overload_form.value if nodes else "overload"
                raise self.ctx.error(
                    f"@{decorator} variants of '{info.name}' have identical "
                    f"parameter types ({params_str}){prev_loc_hint}; overloads "
                    f"must differ in at least one parameter type, not just "
                    f"the return type",
                    node,
                )
            seen[key] = i

    def register_globals(self, stmts: list[TpyStmt]) -> None:
        """Register top-level variable declarations in global scope.

        Only registers explicitly typed globals here. Untyped globals are
        fully analyzed in analyze_top_level, which provides proper context
        for list literal type inference.
        """
        for stmt in stmts:
            # A `Final` is typed and bound by the module-constants step,
            # which reads its value; a declaration whose annotation leaves
            # a part of its type to the value (`G: list[_] = [1]`) is bound
            # where its statement fills it (`_fill_declaration_holes`).
            if (isinstance(stmt, TpyVarDecl) and stmt.type
                    and not isinstance(stmt.type, FinalType)
                    and not contains_hole(stmt.type)):
                self.ctx.preregister_global(stmt, stmt.type)


def truth_result_may_be_valid(registry: 'TypeRegistry', method: str,
                              ret: TpyType) -> bool:
    """Whether a `method` (`__bool__` / `__len__` / `__index__`) result of
    declared type `ret` may be valid when a truth test checks it: a bool,
    an integer for a length (an `__index__` class among them), or a value
    whose active member may be one (an Optional, a union, an `Any`, a type
    parameter)."""
    ret = unwrap_send_sync(unwrap_readonly(unwrap_own(unwrap_ref_type(ret))))
    if isinstance(ret, (AnyType, TypeParamRef)):
        return True
    if isinstance(ret, OptionalType):
        return truth_result_may_be_valid(registry, method, ret.inner)
    if isinstance(ret, UnionType):
        return any(truth_result_may_be_valid(registry, method, m)
                   for m in ret.members)
    if is_bool_type(ret):
        return True
    if method == "__bool__":
        return False
    ret_rec = registry.get_record_for_type(ret)
    # Only a length is read through `__index__`: an `__index__` result
    # must be an integer itself.
    return (is_any_int_type(ret) or is_int_enum_type(ret)
            or (method == "__len__" and ret_rec is not None
                and registry.mro_method_definer(ret_rec, "__index__")
                is not None))
