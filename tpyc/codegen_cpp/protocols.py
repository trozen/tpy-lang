"""
TurboPython Protocol/Concept Code Generation

C++20 concept generation from TurboPython protocols and template header utilities.
"""

from __future__ import annotations
from dataclasses import dataclass, replace as dc_replace
from enum import Enum, auto
from typing import TextIO, TYPE_CHECKING

from ..typesys import (
    generic_opt_trait_cpp, readonly_access, type_arg_cpp, ArgPos,
    template_args_cpp,
    TpyType, NominalType, OwnType, TypeParamRef, TypeParamKind, ReadonlyType, VoidType, SelfType,
    MethodSignature, is_protocol_type, implicit_error_return,
    unwrap_readonly, unwrap_ref_type, shadowed_local_cpp_name,
    ConcreteCoroType, unwrap_send_sync,
    unwrap_qualifiers, error_return_uses_borrow_slot,
    protocol_param_alternatives, NONE, is_any_int_type, unwrap_own,
    is_primitive_type, declared_params, requirement_declared_params, DeclaredParam,
    declares_readonly_param,
)
from ..parse import TpyCall, TpyFunction, TpyMethodCall, TpyProtocol, TpyRecord
from .. import qnames
from .context import (
    INDENT, DUNDER_TO_BINARY_OP, DUNDER_TO_REVERSE_BINARY_OP, CodeGenError,
    escape_cpp_name, qualified_cpp_name, expand_cpp_template, forward_param,
)
from ..type_def_registry import (
    is_enum_type, is_str_type, protocol_info_of, is_subtype, type_def_of)
from ..sema.protocols import Vtable, protocol_is_const
from ..emitted_members import (
    EmittedMember, MemberKind, MemberSignature, ProtocolParamInfo,
    is_static_protocol_param, protocol_return, record_emitted_members,
    resolve_protocol_type, return_is_deduced, static_protocol_params,
)
from ..sema.dyn_erasure import (DynEntry, DynSlotEntry, dyn_forward_ok,
                                record_inherits_dynamic)
from ..symbol_binding import lookup_imported, SymbolKind
from ..identity_map import IdentityMap, IdentitySet
from ..sema.arg_binding import callable_with_no_argument
from ..modules.defs import UNARYOP_TO_METHOD
from ..modules.type_resolution import get_iterable_element_type

if TYPE_CHECKING:
    from .context import CodeGenContext
    from .functions import MethodEmitMode
    from ..typesys import ProtocolInfo, TypeRegistry

# Adapter/RefAdapter template parameter name for the concrete impl type.
# `_GENERIC` is used inside the partial-spec template that's parameterized
# over the protocol's own type params; it uses the reserved `__tpy_` prefix
# to avoid colliding with any user-chosen identifier. `_NON_GENERIC` is the
# historical name kept for snapshot stability when the protocol has no type
# params.
_ADAPTER_IMPL_GENERIC = "__tpy_Impl"
_ADAPTER_IMPL_NON_GENERIC = "T"


def protocol_param_template_name(pname: str) -> str:
    """Deduced template-argument name for a static-protocol param.

    Shared `T_<pname>` spelling for the resumable-coro sites that must agree
    on one name: the coro template-header declaration (`_protocol_template_parts`),
    the captured-param frame field (`_classify_params`), and a for-loop over
    the param (`_analyze_for_strategy`). The raw (unescaped) `pname` is used
    deliberately so all three agree even when `pname` is a C++ keyword --
    escaping here would diverge from the declaration. (The non-coro
    template-header path in this module still inlines the spelling; those
    sites are independent of the resumable frame.)
    """
    return f"T_{pname}"


def concept_subject_cpp(pname: str) -> str:
    """The subject of a CONCEPT term over a static-protocol param: every
    `Concept<T_x...>` test spells its template argument here. A forwarding
    parameter deduces `R&` for an lvalue argument, and a marker concept
    (`Copyable`, `Default`) answers differently for the reference, so the
    test is on the referred type. The None test
    `std::same_as<T_x, std::nullptr_t>` deliberately does not come here."""
    return f"std::remove_cvref_t<{protocol_param_template_name(pname)}>"


def fn_param_template_name(pname: str) -> str:
    """Deduced template-argument name for an `Fn` (callable) param in a
    resumable coro/generator frame. Sibling of `protocol_param_template_name`:
    same raw-`pname` discipline so the template-header declaration, the frame
    field, and the struct instantiation all agree even for C++-keyword names.
    Distinct `F_` prefix avoids colliding with a protocol param's `T_<pname>`.
    """
    return f"F_{pname}"


def is_marker_only_bound(bound: NominalType) -> bool:
    """True for the Send / Sync marker-protocol bounds, which must lower to an
    unconstrained `typename T` rather than a C++ concept constraint.

    Unlike `ValueType` / `Copyable` (whose traits C++ codegen actually consumes
    -- pass-by-value vs reference, `.clone()` validity -- and which therefore
    carry an emitted/std per-record signal), Send/Sync drive no codegen decision:
    they are a pure compile-time safety gate that sema evaluates via
    `satisfies_bound`. Generated C++ never reads `is_send<T>` for a user record,
    so emitting a per-record `is_send`/`is_sync` mirror would be compile-time
    bloat with no consumer, and the `requires Send<T>` it would satisfy is
    redundant with the sema check that already ran. So a Send/Sync bound is
    deliberately sema-only and must not lower to a C++ constraint. Same canonical
    identity `sema/protocols.py` uses for these markers.
    """
    return bound.qualified_name() in qnames.SEMA_ONLY_MARKER_PROTOCOLS


def _qualify_protocol_via_qname(protocol: NominalType, analyzer) -> str | None:
    """Fallback qualification for protocols not bound in the current
    module's attributes -- e.g. implicit-stdlib protocols referenced
    only through a sema-synthesized type like `Cancellable[T]`
    constructed by `make_cancellable` for async-def returns. Skips
    when the protocol lives in the current module (the bare local
    name is correct there)."""
    qname = protocol._module_qname
    if not qname or "." not in qname:
        return None
    source_module, original_name = qname.rsplit(".", 1)
    if source_module == analyzer.ctx.module_name:
        return None
    return qualified_cpp_name(source_module, original_name)


def _protocol_args_cpp(protocol: NominalType) -> str:
    """A `@dynamic` protocol's type arguments, by its TypeDef's facts: an
    `Own[X]` is not part of a protocol's identity (`own_arg_is_identity`),
    so `Bag[Own[R]]` is `Bag<R>` and `Maker[Own[Shape]]` holds the owned
    `std::unique_ptr<Shape>`."""
    return template_args_cpp(protocol.name, type_def_of(protocol),
                             protocol.type_args, lambda a: a.to_cpp_tag())


def dynamic_base_name(protocol: NominalType, analyzer) -> str:
    """The (possibly qualified) C++ base class name for a @dynamic protocol.

    Type args render through `t.to_cpp()`; for unresolved TypeParamRef
    args (inside a nested template emission) this is the bare name `T`,
    so the same helper covers both call-site instantiations
    (`Awaitable<int32_t>`) and nested-template references (`Awaitable<T>`).

    For protocols that are both @dynamic and @native (cpp_concept set),
    the C++ class name comes from the @native annotation -- the abstract
    base lives in a runtime header rather than codegen output. Used by
    Throwable (`@native("tpy::Throwable") @dynamic`) to bridge to
    `runtime/cpp/include/tpy/throwable.hpp::tpy::Throwable`.
    """
    protocol_info = protocol_info_of(protocol)
    if protocol_info and protocol_info.cpp_concept:
        base = protocol_info.cpp_concept
        if protocol.type_args:
            args_cpp = _protocol_args_cpp(protocol)
            return f"{base}<{args_cpp}>"
        return base
    name = protocol.name
    qual = lookup_imported(
        analyzer.ctx.module_attributes, name,
        SymbolKind.PROTOCOL_STATIC, SymbolKind.PROTOCOL_DYNAMIC)
    if qual is not None:
        source_module, original_name = qual
        base = qualified_cpp_name(source_module, original_name)
    else:
        # A local @dynamic protocol whose name a member shadows must render
        # fully-qualified (same shadow-qualification as records/enums).
        base = (_qualify_protocol_via_qname(protocol, analyzer)
                or shadowed_local_cpp_name(protocol._module_qname)
                or name)
    if protocol.type_args:
        args_cpp = _protocol_args_cpp(protocol)
        return f"{base}<{args_cpp}>"
    return base


def dynamic_adapter_type(protocol: NominalType, concrete_cpp: str,
                         analyzer) -> str:
    """The owning adapter type: `::tpy::Adapter<Base, Concrete>`."""
    return f"::tpy::Adapter<{dynamic_base_name(protocol, analyzer)}, {concrete_cpp}>"


def dynamic_ref_adapter_type(protocol: NominalType, concrete_cpp: str,
                             analyzer, *, const: bool = False) -> str:
    """The non-owning adapter type: `::tpy::RefAdapter<Base, Concrete>`, or
    `::tpy::RefAdapter<Base, const Concrete>` over a const source."""
    impl = f"const {concrete_cpp}" if const else concrete_cpp
    return f"::tpy::RefAdapter<{dynamic_base_name(protocol, analyzer)}, {impl}>"


def dyn_slot_cpp(protocol: NominalType, entry: DynSlotEntry,
                 concrete_cpp: str, analyzer) -> 'str | None':
    """The slot spelling of a `dyn_entry` verdict (`concrete_cpp`: the
    conformer's rendered type), None for an ALIAS (no slot)."""
    if entry.entry is DynEntry.CONCRETE:
        return concrete_cpp
    if entry.entry is DynEntry.OWNING:
        return dynamic_adapter_type(protocol, concrete_cpp, analyzer)
    if entry.entry is DynEntry.REF:
        return dynamic_ref_adapter_type(protocol, concrete_cpp, analyzer,
                                        const=entry.const)
    return None


def narrow_cast_rhs(cpp_type: str, check_type: TpyType,
                    source_inner: 'TpyType | None', cast_arg: str, *,
                    is_const: bool, analyzer) -> str:
    """Build the pointer-producing RHS that narrows `cast_arg` (a
    `[const] P*` payload pointer) to a `[const] Sub*` for isinstance
    dispatch. The result is used as the if-init / extraction-local
    initializer and, against nullptr, as the branch condition.

    An inheritance conformer (or a polymorphic-class root, which has no
    structural conformers) uses `dynamic_cast`. A STRUCTURAL conformer of
    a @dynamic protocol routes through `tpy::dyn_adapter_cast`, which
    unwraps the `Adapter`/`RefAdapter` the structural value sits inside --
    a plain `dynamic_cast<Sub*>` would always fail there. The structural
    overload infers const-ness from `cast_arg`, so `is_const` only shapes
    the `dynamic_cast` form. Module-level (analyzer-pure) so every caller
    shares one composition."""
    base = _adapter_cast_base(check_type, source_inner, analyzer)
    if base is not None:
        return f"::tpy::dyn_adapter_cast<{base}, {cpp_type}>({cast_arg})"
    const_pfx = "const " if is_const else ""
    return f"dynamic_cast<{const_pfx}{cpp_type}*>({cast_arg})"


def narrow_cast_member(cpp_type: str, check_type: TpyType,
                       source_inner: 'TpyType | None', *,
                       is_const: bool, analyzer) -> str:
    """`check_type` as a member of `::tpy::isinstance_any_of`: the type its
    `narrow_cast_rhs` cast targets, or `::tpy::Adapted<Base, T>` for a
    structural conformer that cast reaches through the adapter."""
    base = _adapter_cast_base(check_type, source_inner, analyzer)
    if base is not None:
        return f"::tpy::Adapted<{base}, {cpp_type}>"
    return f"const {cpp_type}" if is_const else cpp_type


def _adapter_cast_base(check_type: TpyType, source_inner: 'TpyType | None',
                       analyzer) -> 'str | None':
    """The @dynamic base a structural conformer `check_type` sits behind in
    an adapter, or None when a `dynamic_cast` reaches it."""
    if (is_protocol_type(source_inner)
            and isinstance(check_type, NominalType)
            and not record_inherits_dynamic(check_type, source_inner,
                                            analyzer.registry)):
        return dynamic_base_name(source_inner, analyzer)
    return None


class ReturnSlot(Enum):
    """What a function's C++ return holds (`_resolve_return_type` spells it)."""
    PROTOCOL = "protocol"   # the @dynamic base by reference, or deduced `auto`
    PLAIN = "plain"         # `to_cpp_return`'s form
    EXPECTED = "expected"   # `std::expected<storage form, E>`
    EXPECTED_BORROW = "expected_borrow"  # `std::expected<val_or_ref<T>, E>`


def return_slot_kind(return_type: TpyType, *, error_return: bool) -> ReturnSlot:
    """The slot a return of `return_type` takes, `@error_return` or not."""
    if protocol_return(return_type) is not None:
        return ReturnSlot.PROTOCOL
    if not error_return:
        return ReturnSlot.PLAIN
    if error_return_uses_borrow_slot(return_type):
        return ReturnSlot.EXPECTED_BORROW
    return ReturnSlot.EXPECTED


def signature_return_cpp(return_type: TpyType, analyzer, *,
                         const: bool = False,
                         cpp_error: str | None = None,
                         payload: bool = False) -> str:
    """A function signature's C++ return spelling, `Base&` for a @dynamic
    protocol: one spelling for every function form, a nested def's lambda
    included. `cpp_error` wraps it in `std::expected<T, E>`; `payload`
    spells instead the type a returned value is built at -- inside the
    `std::expected` its success value (`val_or_ref`'s referent where the
    payload is a borrow)."""
    slot = return_slot_kind(return_type, error_return=cpp_error is not None)
    if slot is ReturnSlot.PROTOCOL:
        unwrapped = protocol_return(return_type)
        if not return_is_deduced(return_type):
            base = dynamic_base_name(unwrapped, analyzer)
            if const or isinstance(unwrap_ref_type(return_type), ReadonlyType):
                ret = f"const {base}&"
            else:
                ret = f"{base}&"
            if cpp_error and not payload:
                if const or isinstance(unwrap_ref_type(return_type), ReadonlyType):
                    inner = f"::tpy::val_or_ref<const {base}>"
                else:
                    inner = f"::tpy::val_or_ref<{base}>"
                return f"std::expected<{inner}, {cpp_error}>"
            return ret
        return "auto"
    if slot is ReturnSlot.PLAIN:
        if const:
            return return_type.to_cpp_return_const()
        return return_type.to_cpp_return()
    # std::expected can't hold references. For reference-returned types
    # (where the plain return is T&) -- including recursive-union wrappers
    # -- use val_or_ref<T> which stores by pointer. A const / readonly
    # return keeps the const through the stored pointer
    # (val_or_ref<const T>), mirroring the @dynamic-protocol branch above.
    inner_type = unwrap_ref_type(unwrap_readonly(return_type))
    inner = inner_type.to_cpp()
    if slot is ReturnSlot.EXPECTED_BORROW:
        inner = type_arg_cpp(inner_type, ArgPos.BORROW, lambda t: t.to_cpp())
        if const or isinstance(unwrap_ref_type(return_type), ReadonlyType):
            inner = f"const {inner}"
        if payload:
            return inner
        inner = f"::tpy::val_or_ref<{inner}>"
    if payload:
        return inner
    return f"std::expected<{inner}, {cpp_error}>"


@dataclass(frozen=True)
class MemberDef:
    """Where one member body of a record is defined: ``mode`` is "inline"
    for a body kept in the struct, else its out-of-line partition.
    ``template``: the member has a C++ template head (its class's, its own,
    or both), so its definition goes to the end of the header
    (`gen_record_template_defs`) rather than the def_hpp pass.
    ``deduced``: a def_hpp body whose return C++ deduces, defined before the
    module's recursive-union wrappers (a constraint the wrapper spells may
    need it), where the other def_hpp bodies follow them."""
    mode: MethodEmitMode
    template: bool
    deduced: bool = False


def member_def(sig: MemberSignature, *, cycle_member: bool,
               small: bool = True, variant: bool = False) -> MemberDef:
    """The one placement rule for a member body. A template body must be
    visible wherever it is instantiated, so it is defined `inline` in the
    header -- after every declaration, where it can use any class or
    function the module declares -- except a deduced return, which C++
    needs before the member's first use, so that body stays in the struct;
    so does an overload set ``variant``'s, where a caller defined after the
    structs finds it deduced. Any other body is defined at namespace scope
    (bodies referencing each other's records impose no struct order): in
    the header when it is small, so call sites inline without LTO, or when
    its return is deduced, so every caller can deduce it; else in the .cpp.
    A cycle member puts every one of those in the .cpp: its .hpp sees only
    `<peer>_fwd.hpp` (BUGS.md#deduced-return-member-body-uses-later-declaration
    has what each place does not serve)."""
    if sig.deduced and (sig.template or variant):
        return MemberDef("inline", sig.template)
    if sig.template:
        return MemberDef("def_hpp", True)
    if cycle_member or not (small or sig.deduced):
        return MemberDef("def_cpp", False)
    return MemberDef("def_hpp", False, sig.deduced)


DUNDER_TO_UNARY_OP = {method: op for op, method in UNARYOP_TO_METHOD.items()}


class ShimKind(Enum):
    """A delegating function a record's C++ adds for a dunder."""
    # Hidden friend `operator OP([const] Rec& lhs, x)`.
    BINARY = auto()
    # Hidden friend `operator OP(x, [const] Rec& rhs)` of a reflected dunder.
    REFLECTED = auto()
    # Hidden friend `operator OP([const] Rec& operand)`.
    UNARY = auto()
    # Members forwarding to their dunder.
    SUBSCRIPT = auto()
    CALL = auto()
    DEREF = auto()
    SIZE = auto()

    @property
    def friend(self) -> bool:
        return self in (ShimKind.BINARY, ShimKind.REFLECTED, ShimKind.UNARY)


@dataclass(frozen=True)
class Shim:
    """One delegating function of a record's C++ and the emitted member(s) it
    forwards to: a SUBSCRIPT's are the defs sharing one index type, a
    DEREF's every `__deref__` (an `@auto_readonly` pair renders a const and a
    mutable overload), any other one def. A friend operator is a hidden
    friend, defined in the struct: ordinary lookup does not see it, so a
    reversed `==` stays a candidate beside the class's `!=` (C++20). A
    member shim is a one-line body placed with its target (`member_def` of
    the target's signature). ``op`` is a friend's C++ operator token."""
    kind: ShimKind
    targets: tuple[EmittedMember, ...]
    op: str = ""


@dataclass(frozen=True)
class RecordEmission:
    """`record_emission`'s result: every emitted member of a record
    and the shims delegating to them, in their struct order."""
    members: list[EmittedMember]
    shims: list[Shim]


def record_emission(record: TpyRecord,
                    registry: 'TypeRegistry') -> RecordEmission:
    """`record_emitted_members` with the shims delegating to them -- the
    one list codegen's placement plan and the import-cycle gate (which
    runs before body analysis) both walk."""
    members = record_emitted_members(record)
    return RecordEmission(members, _record_shims(record, members, registry))


def has_method_or_field(record: TpyRecord, name: str) -> bool:
    """Whether `record` declares a method or a field named `name`."""
    return (any(m.name == name for m in record.methods)
            or any(f.name == name for f in record.fields))


def _record_shims(record: TpyRecord, members: list[EmittedMember],
                  registry: 'TypeRegistry') -> list[Shim]:
    """The shims of `record` over its emitted ``members``, in struct order:
    `operator[]`, the binary and reflected friends, `operator*`, `size()`,
    `operator()`, the unary friends. A dunder no member emits (a bodyless
    binding) gets none."""
    by_func: IdentityMap[TpyFunction, EmittedMember] = IdentityMap()
    for entry in members:
        if entry.kind not in (MemberKind.CTOR, MemberKind.DESTRUCTOR):
            by_func[entry.func] = entry
    # Stubs in their source order (a variant's entry is listed at its
    # implementation).
    emitted = [by_func[m] for m in record.methods if m in by_func]

    def named(name: str) -> list[EmittedMember]:
        return [e for e in emitted if e.func.name == name]

    shims: list[Shim] = []
    # Grouped by the bare index type: an `@auto_readonly` pair's clones
    # carry it projected per side.
    by_index: dict[str, list[EmittedMember]] = {}
    for entry in named("__getitem__"):
        if entry.func.params:
            key = str(unwrap_qualifiers(entry.func.params[0][1]))
            by_index.setdefault(key, []).append(entry)
    shims.extend(Shim(ShimKind.SUBSCRIPT, tuple(group))
                 for group in by_index.values())
    for entry in emitted:
        name = entry.func.name
        # C++ has no floor-division operator: `/` would collide with
        # `__truediv__`'s and floor-divide external C++ `a / b`. TPy call
        # sites dispatch `//` through the method.
        if not entry.func.params or name in ("__floordiv__", "__rfloordiv__"):
            continue
        if name in DUNDER_TO_BINARY_OP:
            shims.append(Shim(ShimKind.BINARY, (entry,),
                              DUNDER_TO_BINARY_OP[name]))
        elif name in DUNDER_TO_REVERSE_BINARY_OP:
            shims.append(Shim(ShimKind.REFLECTED, (entry,),
                              DUNDER_TO_REVERSE_BINARY_OP[name]))
    deref = named("__deref__")
    if deref:
        shims.append(Shim(ShimKind.DEREF, tuple(deref)))
    # The `__len__` `size()` calls with no argument. One whose result does
    # not convert to `size_t` (a str, an Optional) gets no C++ `size()`,
    # and a consuming one none to call it from: it runs on an rvalue,
    # `size() const` has none.
    info = registry.get_record(record.name)
    callable_lengths = IdentitySet(
        fi.variant_decl for fi in (
            info.get_method_overloads("__len__") if info is not None else ())
        if not fi.is_consuming
        and callable_with_no_argument(fi.params, registry))
    length = next((e for e in named("__len__") if e.func in callable_lengths),
                  None)
    if (length is not None and not has_method_or_field(record, "size")
            and _size_convertible(length.func.return_type)):
        shims.append(Shim(ShimKind.SIZE, (length,)))
    shims.extend(Shim(ShimKind.CALL, (entry,)) for entry in named("__call__"))
    shims.extend(Shim(ShimKind.UNARY, (entry,),
                      DUNDER_TO_UNARY_OP[entry.func.name])
                 for entry in emitted
                 if entry.func.name in DUNDER_TO_UNARY_OP
                 and not entry.func.params)
    return shims


class ProtocolGenerator:
    """Generates C++20 concepts from TurboPython protocols."""

    def __init__(self, ctx: CodeGenContext):
        self.ctx = ctx

    def resolve_type_for_codegen(self, typ: TpyType) -> TpyType:
        return resolve_protocol_type(typ)

    def is_static_protocol_param(self, typ: TpyType) -> bool:
        return is_static_protocol_param(typ)

    def get_all_protocol_params(
        self, params: list[tuple[str, TpyType]]
    ) -> list[ProtocolParamInfo]:
        return static_protocol_params(params)

    def get_concept_name(self, protocol: NominalType) -> str:
        """Get the C++ concept name for a protocol type.

        For @dynamic protocols the concept is renamed to __{Name}_Concept__
        so the clean name is free for the base class struct.
        Non-dynamic protocols keep their original name.
        """
        # Unified lookup via registry
        protocol_info = protocol_info_of(protocol)
        if protocol_info and protocol_info.cpp_concept:
            return protocol_info.cpp_concept
        is_dynamic = protocol_info is not None and protocol_info.is_dynamic
        # Check if this is an imported protocol from another user module
        qual = lookup_imported(
            self.ctx.analyzer.ctx.module_attributes, protocol.name,
            SymbolKind.PROTOCOL_STATIC, SymbolKind.PROTOCOL_DYNAMIC)
        if qual is not None:
            source_module, original_name = qual
            cpp_name = f"__{original_name}_Concept__" if is_dynamic else original_name
            return qualified_cpp_name(source_module, cpp_name)
        # Protocol from a bare-imported module (import typing + typing.Sized)
        if protocol_info and protocol_info.module and protocol_info.module in self.ctx.user_module_imports:
            cpp_name = f"__{protocol.name}_Concept__" if is_dynamic else protocol.name
            return qualified_cpp_name(protocol_info.module, cpp_name)
        # Protocol from an implicit stdlib module (typing, tpy) -- needs qualified name
        if protocol_info and protocol_info.module and protocol_info.module in self.ctx.all_user_modules:
            cpp_name = f"__{protocol.name}_Concept__" if is_dynamic else protocol.name
            return qualified_cpp_name(protocol_info.module, cpp_name)
        # Protocol defined in the current module (or unknown origin fallback)
        return f"__{protocol.name}_Concept__" if is_dynamic else protocol.name

    def get_dynamic_base_name(self, protocol: NominalType) -> str:
        return dynamic_base_name(protocol, self.ctx.analyzer)

    def dynamic_narrow_cast_rhs(
        self, cpp_type: str, check_type: TpyType, source_inner: 'TpyType | None',
        cast_arg: str, *, is_const: bool,
    ) -> str:
        return narrow_cast_rhs(cpp_type, check_type, source_inner, cast_arg,
                               is_const=is_const, analyzer=self.ctx.analyzer)

    def dyn_protocol_forward_ok(self, source: TpyType, target: TpyType) -> bool:
        return dyn_forward_ok(source, target, self.ctx.analyzer)

    def directly_implements_dynamic(self, concrete_type: TpyType, protocol: NominalType) -> bool:
        return record_inherits_dynamic(concrete_type, protocol,
                                       self.ctx.analyzer.registry)

    def gen_record_template_parts(
        self,
        type_params: list[str],
        type_param_bounds: dict[str, NominalType],
        type_param_kinds: list[TypeParamKind] | None = None,
        unnamed: bool = False,
    ) -> list[str]:
        """Render the per-param parts of a generic record's template header.
        `unnamed` drops the parameter names (a friend redeclaration inside the
        record, where a name could shadow one of the record's own).

        For unbounded TYPE params: `typename T`
        For protocol-bounded TYPE params: `Comparable T` / `Sequence<int32_t> T`
        For INT params: `std::size_t N`
        For class / type-param bounds (not C++ concepts): `typename T` -- the
        TPy-side subtype bound is enforced at the call site (satisfies_bound).
        """
        template_parts = []
        for i, tp in enumerate(type_params):
            kind = type_param_kinds[i] if type_param_kinds and i < len(type_param_kinds) else TypeParamKind.TYPE
            name = "" if unnamed else f" {tp}"
            if kind == TypeParamKind.INT:
                template_parts.append(f"std::size_t{name}")
            elif (tp in type_param_bounds and is_protocol_type(type_param_bounds[tp])
                    and not is_marker_only_bound(type_param_bounds[tp])):
                bound = type_param_bounds[tp]
                concept_name = self.get_concept_name(bound)
                if bound.type_args:
                    type_args_cpp = ", ".join(t.to_cpp_tag() for t in bound.type_args)
                    template_parts.append(f"{concept_name}<{type_args_cpp}>{name}")
                else:
                    template_parts.append(f"{concept_name}{name}")
            else:
                template_parts.append(f"typename{name}")
        return template_parts

    def gen_record_template_header(
        self,
        type_params: list[str],
        type_param_bounds: dict[str, NominalType],
        type_param_kinds: list[TypeParamKind] | None = None
    ) -> str:
        parts = self.gen_record_template_parts(type_params, type_param_bounds, type_param_kinds)
        return f"template<{', '.join(parts)}>"

    def record_template_args(self, record_name: str | None) -> tuple[str, ...]:
        """The enclosing record's type params, or () for a free function or a
        member of a non-generic record."""
        if not record_name:
            return ()
        info = self.ctx.analyzer.registry.get_record(record_name)
        if info is None or not info.type_params:
            return ()
        return tuple(info.type_params)

    def record_template_parts(self, record_name: str | None) -> list[str]:
        """The enclosing record's template-head parts for an out-of-class
        member definition. Spelled by `gen_record_template_parts`, as the
        class's own head is, because C++ rejects a definition whose head is
        not constraint-equivalent to the class's (`Iterable<int32_t> T` vs
        `typename T`)."""
        if not record_name:
            return []
        info = self.ctx.analyzer.registry.get_record(record_name)
        if info is None or not info.type_params:
            return []
        return self.gen_record_template_parts(
            list(info.type_params),
            info.type_param_bounds or {},
            info.type_param_kinds)

    def record_template_head(self, record_name: str | None) -> str:
        """`template<...>` line opening an out-of-class definition of a
        member of a generic record, or "" for a non-generic one."""
        parts = self.record_template_parts(record_name)
        return f"template<{', '.join(parts)}>\n" if parts else ""

    def record_cpp_qualifier(self, record_name: str) -> str:
        """The class qualifier of an out-of-class member definition at
        namespace scope: `Outer::Inner`, with the class template's args
        (`Box<T>`) for a member of a generic record."""
        q = escape_cpp_name(record_name.replace(".", "::"))
        args = self.record_template_args(record_name)
        return f"{q}<{', '.join(args)}>" if args else q

    def _concept_constraint(self, subject: str, ptype: NominalType) -> str:
        """Build the concept constraint expression over the C++ type `subject`.

        Returns e.g. '::tpy::Sized<T_items>' or '::tpy::Sequence<T_items, int32_t>'.
        """
        concept_name = self.get_concept_name(ptype)
        if ptype.type_args:
            type_args_cpp = ", ".join(t.to_cpp_tag() for t in ptype.type_args)
            return f"{concept_name}<{subject}, {type_args_cpp}>"
        return f"{concept_name}<{subject}>"

    def concept_test_cpp(self, var_name: str,
                         alternatives: 'tuple[TpyType, ...]',
                         declared_type: 'TpyType | None',
                         negated: bool) -> str:
        """The one compile-time test "the template argument of `var_name`
        is one of `alternatives`" (protocols and None, from the declared
        parameter type's alternatives or a protocol isinstance checks),
        either polarity: the isinstance guard, `assert isinstance`, the
        `is None` guard and the post-statement wrap all render it.

        On a nullable parameter `std::nullptr_t` stands for None, and a
        concept may accept it (Sized, Iterable through `const char*`), so a
        protocol term there is `(!same_as<T_x, nullptr_t> && Concept<T_x>)`.
        Only None, or every protocol and no None, is the None / not-None
        test, whose negation flips the `same_as` directly. Every term with
        an operator and every multi-term result is parenthesized, so a
        caller may join results with `&&` or prefix `!`.

        Invariant: code reached inside a wrap implies the wrap's test, and
        a terminating guard and the wrap after it keep at least one of the
        two per instantiation, never neither (an argument satisfying both
        keeps both; the wrap is then dead after the guard's exit)."""
        param_alts = (protocol_param_alternatives(declared_type,
                                                  resolve_protocol_type)
                      if declared_type is not None else None) or ()
        nullable = NONE in param_alts
        chosen = [a if a is NONE else resolve_protocol_type(a)
                  for a in alternatives]
        protocols = [a for a in chosen if a is not NONE]
        null = (f"std::same_as<{protocol_param_template_name(var_name)}, "
                f"std::nullptr_t>")
        param_protocols = [a for a in param_alts if a is not NONE]
        if nullable and (not protocols or (
                NONE not in chosen
                and all(any(a == b for b in param_protocols)
                        for a in protocols)
                and all(any(a == b for b in protocols)
                        for a in param_protocols))):
            return null if bool(protocols) == negated else f"!{null}"
        terms = [self._concept_constraint(concept_subject_cpp(var_name), a)
                 for a in protocols]
        if nullable:
            terms = [f"(!{null} && {t})" for t in terms]
        if NONE in chosen:
            terms.insert(0, null)
        test = terms[0] if len(terms) == 1 else f"({' || '.join(terms)})"
        if not negated:
            return test
        return f"(!{test})" if test.startswith("(") else f"(!({test}))"

    def gen_combined_template_header(
        self,
        type_params: list[str],
        protocol_params: list[ProtocolParamInfo],
        type_param_bounds: dict[str, NominalType] | None = None,
        *, emit_defaults: bool = True,
        type_param_kinds: list[TypeParamKind] | None = None,
    ) -> str:
        """Generate template header combining type parameters and concept constraints.

        For generic functions: template<typename T> / template<std::size_t N>
        For generic functions with protocols: template<typename T, ::tpy::Sized T_items>
        For bounded type params: template<Comparable T>
        For protocol unions: template<typename T_items> requires (A<T_items> || B<T_items>)
        """
        template_parts = self.gen_record_template_parts(
            type_params, type_param_bounds or {}, type_param_kinds)

        # Add protocol params with concept constraints
        requires_parts = []
        for info in protocol_params:
            pname = info.name
            if any(is_marker_only_bound(p) for p in info.protocols):
                # A Send / Sync alternative is sema's gate alone, as at a
                # bounded type parameter: no C++ constraint.
                default_part = (" = std::nullptr_t"
                                if info.has_none and emit_defaults else "")
                template_parts.append(f"typename T_{pname}{default_part}")
            # Single required protocol: clean `Concept T_x` syntax
            elif len(info.protocols) == 1 and not info.has_none:
                ptype = info.protocols[0]
                concept_name = self.get_concept_name(ptype)
                if ptype.type_args:
                    type_args_cpp = ", ".join(t.to_cpp_tag() for t in ptype.type_args)
                    template_parts.append(f"{concept_name}<{type_args_cpp}> T_{pname}")
                else:
                    template_parts.append(f"{concept_name} T_{pname}")
            else:
                # Multiple protocols or nullable: typename + requires clause.
                # `nullptr_t` here is the *nullable-static-protocol-param*
                # sentinel (e.g. `def f(p: Sized | None)` -- the param accepts
                # nullptr at the C++ level so `f(None)` lowers to a call with
                # no arg). This is distinct from `None` as a value-bearing
                # generic type argument (which lowers to std::monostate via
                # NoneType.to_cpp): the protocol-template default is matched
                # by passing literal `nullptr` and gated by `if constexpr`
                # bodies, never stored as a value.
                default_part = " = std::nullptr_t" if info.has_none and emit_defaults else ""
                template_parts.append(f"typename T_{pname}{default_part}")
                constraints = []
                if info.has_none:
                    constraints.append(self.concept_test_cpp(
                        pname, (NONE,), None, False))
                for proto in info.protocols:
                    constraints.append(self._concept_constraint(f"T_{pname}", proto))
                requires_parts.append(f"({' || '.join(constraints)})")

        if not template_parts:
            return ""
        result = f"template<{', '.join(template_parts)}>\n"
        if requires_parts:
            result += f"  requires {' && '.join(requires_parts)}\n"
        return result

    def _step_may_own(self, ret: TpyType) -> bool:
        """An `__iter__` requirement returning `ret` hands out owned steps
        at some conforming use: its step is `Own[...]`, or a type parameter
        of the protocol (bound per use, `Own[R]` at an owning element
        slot). A `Self` or concrete non-owned step never does."""
        if not is_protocol_type(ret):
            return False
        step = get_iterable_element_type(ret, self.ctx.analyzer.registry,
                                         keep_own=True)
        return isinstance(step, (OwnType, TypeParamRef))

    def collect_concept_methods(self, pi: 'ProtocolInfo | None') -> list[MethodSignature]:
        return self.ctx.analyzer.protocols.collect_protocol_methods(pi)

    def collect_concept_fields(self, pi: 'ProtocolInfo | None') -> list[tuple[str, TpyType]]:
        return self.ctx.analyzer.protocols.collect_protocol_fields(pi)

    def gen_concept_decl(self, out: TextIO, protocol: TpyProtocol) -> None:
        """Generate a C++20 concept for a user-defined protocol.

        SelfType in method signatures is rendered as the template parameter
        with its reference stripped (`std::remove_cvref_t<T>`), so a forwarding
        parameter's deduced `X&` checks `X + X -> X`.

        For generic protocols like Container[T], we generate:
        - template<typename T, typename _T0> where T is the checked type and _T0 is the protocol's T
        - Usage: Container<int32_t> V means V must satisfy Container<V, int32_t>

        For protocol inheritance, includes requirements from all parent protocols.

        Protocols with cpp_concept (e.g. @native marker protocols) are backed by
        runtime C++ concepts and don't need generated concept definitions.

        Returns True if a concept was emitted, False if skipped.
        """
        # Skip protocols backed by runtime C++ concepts
        protocol_info = self.ctx.analyzer.registry.scan_by_short_name(protocol.name)
        if protocol_info and protocol_info.cpp_concept:
            return False
        # For @dynamic protocols, forward-declare the abstract base struct so
        # the concept can mention the protocol's own type in method signatures
        # (e.g. `clone(self) -> Own[Self]` lowering to `std::unique_ptr<Proto>`
        # inside a convertible_to constraint). The base struct is fully defined
        # by gen_dynamic_base_class below; concept constraints only require
        # the type to be complete at instantiation time.
        if protocol.is_dynamic:
            self.emit_dynamic_base_forward_decl(out, protocol)
        self.ctx.emit_declaration_echo(out, protocol.loc)
        # Build template params: T (checked type) + one for each protocol type param
        template_params = ["typename T"]
        type_param_map: dict[str, str] = {}  # Protocol type param -> C++ template param
        for i, tp in enumerate(protocol.type_params):
            cpp_param = f"_T{i}"
            template_params.append(f"typename {cpp_param}")
            type_param_map[tp] = cpp_param

        out.write(f"template<{', '.join(template_params)}>\n")

        # Collect all methods including inherited ones
        all_methods = self.collect_concept_methods(protocol_info)
        all_fields_for_decl = self.collect_concept_fields(protocol_info)

        # @dynamic protocols use __{Name}_Concept__ so the clean name is
        # free for the base class struct
        concept_name = (f"__{protocol.name}_Concept__"
                        if protocol.is_dynamic else protocol.name)
        # Marker (no methods, no fields) -> trivially-satisfied concept.
        # An empty `requires(T& t) { }` body is ill-formed in C++20 (GCC/Clang
        # reject it), so emit `= true` instead. Used by markerless @dynamic
        # protocols that act as phylum tags (e.g. Throwable for the exception
        # tree's polymorphism predicate).
        if not all_methods and not all_fields_for_decl:
            out.write(f"concept {concept_name} = true;\n")
            return True
        # The checked type is the storage form: a bound holds at `T = Own[X]`
        # as it does at `X`.
        if protocol_is_const(protocol_info):
            out.write(f"concept {concept_name} = requires(const ::tpy::storage_t<T>& t) {{\n")
        else:
            out.write(f"concept {concept_name} = requires(::tpy::storage_t<T>& t) {{\n")


        def subst_type(typ: TpyType) -> TpyType:
            """Substitute protocol type params recursively in a type."""
            if isinstance(typ, TypeParamRef) and typ.name in type_param_map:
                return dc_replace(typ, name=type_param_map[typ.name])
            return typ.map_inner_types(subst_type)

        def concept_param_cpp(typ: TpyType, const: bool) -> str:
            """C++ type the requires-expression offers for a protocol param.

            The probe must stand where a real argument stands, so it is spelled
            at the param FORM the protocol's own signature declares (`T&` for a
            mutable reference-typed param, `const T&` for one readonly by
            declaration -- `const`, `declared_param` -- the pointer for a
            pointer-repr Optional / union). A prvalue of the bare type cannot bind a conforming
            implementation's `T&`, so the old spelling made every such protocol
            unsatisfiable. Same fact the @dynamic base class reads for its
            virtuals -- the implementation is never consulted.
            """
            resolved = subst_type(typ)
            if unwrap_readonly(unwrap_ref_type(resolved)).is_value_type():
                # A value keeps the owned prvalue: it binds a by-value, a
                # `const&`, a view AND an owning (`Own[str]`) parameter, where
                # the view form would refuse the last one.
                return resolved.to_cpp()
            if const and not declares_readonly_param(resolved):
                return ReadonlyType(resolved).to_cpp_param_type()
            return resolved.to_cpp_param_type()

        def concept_type_cpp(typ: TpyType) -> str:
            """C++ type for concept constraint, with covariant str handling.

            Protocol -> str uses string_view so implementations can return
            any string type (str, StrView, String).
            """
            resolved = subst_type(typ)
            if is_str_type(resolved):
                return "std::string_view"
            # A bare concept parameter is a constraint argument: its tag.
            return resolved.to_cpp_tag()

        for method_sig in all_methods:
            # Generate requirement for each method.
            # SelfType.to_cpp() spells the checked type, so Self needs no substitution.
            # Protocol type params (e.g., T in Container[T]) are mapped to _T0, _T1, etc.
            # A generic `T | None` method result is the trait form its
            # method returns, const where the result is readonly; a field
            # keeps its storage form.
            resolved_ret = subst_type(method_sig.return_type)
            ret_cpp = (generic_opt_trait_cpp(resolved_ret,
                                             readonly_access(resolved_ret))
                       or concept_type_cpp(method_sig.return_type))
            # Skip return type check when the C++ return doesn't match the
            # protocol signature: protocol returns (Iterator[T] -- can't
            # convertible_to a concept), a method with an implicit error
            # return (__next__: C++ returns std::expected<T, StopIteration>,
            # not T), and Self on __iter__
            # (just checks the expression is valid, not the return type).
            skip_return_check = (is_protocol_type(method_sig.return_type)
                                 or implicit_error_return(method_sig.name) is not None
                                 or (isinstance(method_sig.return_type, SelfType)
                                     and method_sig.name not in DUNDER_TO_BINARY_OP))

            # Build the C++ call expression from DUNDER_CPP_TEMPLATES, binary
            # operator map, or direct member call (in that priority order).
            from ..modules import get_dunder_cpp_template
            cpp_tmpl = get_dunder_cpp_template(method_sig.name)
            # Each parameter is offered as declared, its core at its access
            # (`_dynamic_param_list`).
            param_args = [
                f"std::declval<{concept_param_cpp(d.core, d.readonly)}>()"
                for d in requirement_declared_params(method_sig, protocol_info)]
            if (method_sig.name == "__iter__" and not method_sig.params
                    and self._step_may_own(method_sig.return_type)):
                # An iteration whose step is owned, or a protocol parameter
                # an owning element slot instantiates at `Own[...]`
                # (`Iterable[Own[R]]`): the traversal itself, as an owning
                # element parameter runs it (`handover_iter`), so a type
                # passed by value whose only `__iter__` consumes it (`&&`)
                # meets it; a lent argument answers as its `__iter__` does.
                call_expr = "::tpy::handover_iter<T>(t)"
            elif cpp_tmpl is not None:
                # {self} -> t, {0}/{1}/... -> std::declval<ParamCpp>()
                call_expr = expand_cpp_template(
                    cpp_tmpl, "t", *param_args, unevaluated=True)
            elif (method_sig.name in DUNDER_TO_BINARY_OP
                    and method_sig.name not in ("__floordiv__", "__rfloordiv__")
                    and len(method_sig.params) == 1):
                # __floordiv__/__rfloordiv__ have no C++ `//` operator (they would
                # collide with __truediv__'s operator/); fall through to a direct
                # method call, matching the sema DUNDER_CPP_TEMPLATES lowering.
                cpp_op = DUNDER_TO_BINARY_OP[method_sig.name]
                call_expr = f"t {cpp_op} {param_args[0]}"
            else:
                call_expr = f"t.{method_sig.name}({', '.join(param_args)})"

            if skip_return_check:
                out.write(f"{INDENT}{call_expr};\n")
            elif (isinstance(method_sig.return_type, TypeParamRef)
                    and method_sig.return_type.name in type_param_map):
                # A bare type-param return can be instantiated with None
                # (monostate) while a `-> None` conformer compiles to void;
                # proto_result accepts that pairing alongside convertibility.
                out.write(f"{INDENT}{{ {call_expr} }} -> ::tpy::proto_result<{ret_cpp}>;\n")
            else:
                out.write(f"{INDENT}{{ {call_expr} }} -> std::convertible_to<{ret_cpp}>;\n")

        # Collect all fields including inherited ones
        all_fields = self.collect_concept_fields(protocol_info)
        for field_name, field_type in all_fields:
            field_cpp = concept_type_cpp(field_type)
            out.write(f"{INDENT}{{ t.{field_name} }} -> std::convertible_to<{field_cpp}>;\n")

        out.write("};\n")
        return True

    def gen_dynamic_base_class(self, out: TextIO, protocol: TpyProtocol) -> None:
        """Generate abstract base class for a @dynamic protocol.

        Emitted inside the user namespace. The base class gets the protocol's
        clean name (e.g., struct Pet) so C++ interop code can use it directly.
        When this protocol extends other @dynamic protocols, the base class
        inherits from their bases (e.g., NamedPet : Pet).

        For generic @dynamic protocols (e.g. Awaitable[T]), the base is a
        class template parameterized on the protocol's type params; method
        signatures referring to those params render via TypeParamRef.to_cpp()
        which already returns the bare name ("T").

        Note on naming: the *concept* (emitted by gen_concept_decl) renames
        protocol type params to `_T0`, `_T1`, ... because its first slot is
        already taken by the checked type `T`. The base class here uses the
        bare names directly. The two schemes round-trip via the C++20
        abbreviated constraint form -- see gen_dynamic_adapter_specs for the
        construction that bridges them.
        """
        protocol_info = self.ctx.analyzer.registry.scan_by_short_name(protocol.name)
        if protocol_info is None:
            return

        dynamic_parent_bases = [
            self.get_dynamic_base_name(parent)
            for parent in protocol_info.parent_protocols
            if (parent_info := protocol_info_of(parent)) and parent_info.is_dynamic]
        # A @dynamic parent's class declares its own virtuals.
        own_slots = [slot for slot in self.ctx.analyzer.protocols.protocol_vtable(
                         protocol_info).values()
                     if slot.owner is protocol_info]

        if protocol.type_params:
            out.write(self.gen_record_template_header(protocol.type_params, {}) + "\n")
        base_name = protocol.name
        if dynamic_parent_bases:
            bases_str = ", ".join(dynamic_parent_bases)
            out.write(f"struct {base_name} : {bases_str} {{\n")
        else:
            out.write(f"struct {base_name} {{\n")
        for slot in own_slots:
            method_sig = slot.sig
            ret_cpp = self._dynamic_return_type(method_sig)
            const_qual = " const" if slot.readonly else ""
            params_cpp = self._dynamic_param_list(
                method_sig, declared_params((t for _, t in method_sig.params), slot.readonly))
            # A slot inherited from several bases, declared once here so a
            # call through this class names one member.
            override = " override" if slot.combined else ""
            out.write(f"{INDENT}virtual {ret_cpp} {method_sig.name}({params_cpp})"
                      f"{const_qual}{override} = 0;\n")
        out.write(f"{INDENT}virtual ~{base_name}() = default;\n")
        out.write("};\n")

    @staticmethod
    def emit_dynamic_base_forward_decl(out: TextIO, protocol: TpyProtocol) -> None:
        """Write `[template<...>] struct {Proto};` for a @dynamic protocol.

        Two call sites: the concept declaration in this module (so the concept
        body can name the protocol's own base struct inside a `convertible_to`
        constraint) and the cycle-peer `_fwd.hpp` header (so peer translation
        units can refer to the base by name without including the full header).
        """
        cpp_name = protocol.name.replace(".", "::")
        if protocol.type_params:
            tparams = ", ".join(f"typename {tp}" for tp in protocol.type_params)
            out.write(f"template<{tparams}> struct {cpp_name};\n")
        else:
            out.write(f"struct {cpp_name};\n")

    def gen_dyn_protocol_base_trait(self, out: TextIO, protocol: TpyProtocol,
                                    module_namespace: str) -> None:
        """Generate the ``tpy::is_dyn_protocol_base<P>`` specialization only.

        Split from ``gen_dynamic_adapter_specs`` so it can be emitted early
        (right after the protocol forward decl, before any in-module use that
        would implicitly instantiate the primary template via ``Box<P>``,
        ``Adapter<P, T>``, etc.). The full Adapter / RefAdapter specs are
        emitted later (see ``gen_dynamic_adapter_specs``) so their override
        bodies see complete value types referenced in protocol method
        signatures.
        """
        protocol_info = self.ctx.analyzer.registry.scan_by_short_name(protocol.name)
        if protocol_info is None:
            return
        if protocol_info.cpp_concept:
            return
        qbase_name = f"{module_namespace}::{protocol.name}"
        if protocol.type_params:
            tparam_refs = ", ".join(protocol.type_params)
            qbase = f"{qbase_name}<{tparam_refs}>"
            tparam_only = "template<" + ", ".join(f"typename {tp}" for tp in protocol.type_params) + ">"
            out.write(f"{tparam_only}\n")
            out.write(f"struct tpy::is_dyn_protocol_base<{qbase}> : std::true_type {{}};\n\n")
        else:
            out.write(f"template<> struct tpy::is_dyn_protocol_base<{qbase_name}> : std::true_type {{}};\n\n")

    def check_adapter_type_params(self, protocol: TpyProtocol) -> None:
        """A generic `@dynamic` protocol's adapters take one more template
        parameter, `__tpy_Impl`, so the protocol cannot declare a type
        parameter of that name (checked when the module is lowered, so the
        adapter printer never refuses)."""
        protocol_info = self.ctx.analyzer.registry.scan_by_short_name(protocol.name)
        if protocol_info is None or protocol_info.cpp_concept:
            return
        impl = _ADAPTER_IMPL_GENERIC
        if protocol.type_params and impl in protocol.type_params:
            # Without this guard the redeclaration would surface only as a
            # raw C++ error -- give the user a tpyc-level diagnostic.
            raise CodeGenError(
                f"@dynamic protocol '{protocol.name}' cannot declare a "
                f"type parameter named '{impl}' (reserved by the "
                f"@dynamic adapter codegen). Rename the type parameter "
                f"(e.g. 'T').",
                loc=protocol.loc,
            )

    def gen_dynamic_adapter_specs(self, out: TextIO, protocol: TpyProtocol,
                                  module_namespace: str,
                                  user_type_names: set[str] | None = None) -> None:
        """Generate ::tpy::Adapter and ::tpy::RefAdapter partial specializations.

        Emitted at global scope (outside user namespace), following the EnumUtil
        pattern. Uses fully-qualified names for concept and base class.

        For generic @dynamic protocols, both adapters become class templates
        parameterized on the protocol's type params + a concrete impl. The
        concept constraint uses the C++20 abbreviated form `Concept<args>
        Impl`, which desugars to `requires Concept<Impl, args>` -- matching
        the concept signature `template<typename T_checked, typename _T0,
        ...>` emitted by gen_concept_decl.

        ``user_type_names`` is the set of record/protocol short names declared
        in the current module; the adapter overrides qualify any bare
        occurrence of these names with ``module_namespace::`` so they resolve
        from inside the ``tpy::`` namespace (where the user namespace's
        injected names are not visible, and for generic protocols the
        dependent base class is not searched by unqualified lookup).

        The ``tpy::is_dyn_protocol_base<P>`` trait specialization is emitted
        separately by ``gen_dyn_protocol_base_trait`` (called earlier so
        in-module uses of ``Box<P>`` resolve the trait correctly before the
        Adapter spec lands).
        """
        protocol_info = self.ctx.analyzer.registry.scan_by_short_name(protocol.name)
        if protocol_info is None:
            return
        # @native + @dynamic: the runtime owns the abstract base and there
        # is no codegen-emitted concept, so Adapter/RefAdapter specializations
        # cannot be expressed here. Inheritance-only conformance covers the
        # use case (Throwable: every concrete subclass inherits BaseException
        # which inherits the runtime ::tpy::Throwable directly).
        if protocol_info.cpp_concept:
            return

        vtable = self.ctx.analyzer.protocols.protocol_vtable(protocol_info)
        qbase_name = f"{module_namespace}::{protocol.name}"
        qconcept = f"{module_namespace}::__{protocol.name}_Concept__"

        if protocol.type_params:
            impl = _ADAPTER_IMPL_GENERIC
            tparam_decls = [f"typename {tp}" for tp in protocol.type_params]
            tparam_refs = ", ".join(protocol.type_params)
            template_header = ("template<" + ", ".join(
                [*tparam_decls, f"{qconcept}<{tparam_refs}> {impl}"]) + ">")
            # A const source borrows through `RefAdapter<Base, const C>`, so
            # its constraint checks the conformer with the const peeled.
            ref_header = ("template<" + ", ".join(
                [*tparam_decls, f"typename {impl}"]) + "> requires "
                f"{qconcept}<std::remove_const_t<{impl}>, {tparam_refs}>")
            qbase = f"{qbase_name}<{tparam_refs}>"
        else:
            impl = _ADAPTER_IMPL_NON_GENERIC
            template_header = f"template<{qconcept} {impl}>"
            ref_header = (f"template<typename {impl}> requires "
                          f"{qconcept}<std::remove_const_t<{impl}>>")
            qbase = qbase_name

        # -- Owning adapter (for locals and rvalue call-site args) --
        out.write(f"{template_header}\n")
        out.write(f"struct tpy::Adapter<{qbase}, {impl}> : {qbase} {{\n")
        out.write(f"{INDENT}{impl} inner;\n")
        out.write(f"{INDENT}template<typename... Args>\n")
        out.write(f"{INDENT}Adapter(Args&&... args) : inner(std::forward<Args>(args)...) {{}}\n")
        self._gen_adapter_overrides(out, vtable, module_namespace,
                                    user_type_names, held=True)
        out.write("};\n\n")

        # -- Ref adapter (an lvalue source, zero-copy; const for a const one) --
        out.write(f"{ref_header}\n")
        out.write(f"struct tpy::RefAdapter<{qbase}, {impl}> : {qbase} {{\n")
        out.write(f"{INDENT}{impl}& inner;\n")
        out.write(f"{INDENT}RefAdapter({impl}& ref) : inner(ref) {{}}\n")
        self._gen_adapter_overrides(out, vtable, module_namespace,
                                    user_type_names, const_impl_guard=impl)
        out.write("};\n")

    def _gen_adapter_overrides(self, out: TextIO, vtable: Vtable,
                               module_namespace: str = "",
                               user_type_names: set[str] | None = None,
                               const_impl_guard: str | None = None,
                               held: bool = False) -> None:
        """Emit method override bodies shared by owning and ref adapters.

        `const_impl_guard` names the ref adapter's impl parameter: a const
        impl only ever sits behind a `const Base*` (the source is const), so
        a mutating override is unreachable there, and its forward -- a
        non-const call on a const reference -- must not be instantiated; it
        panics instead, so a broken invariant is a diagnosed failure.
        ``held``: the adapter holds ``inner`` by value, so a const override
        already sees it const."""
        for slot in vtable.values():
            method_sig = slot.sig
            ret_cpp = self._dynamic_return_type(method_sig)
            const_qual = " const" if slot.readonly else ""
            decls = declared_params((t for _, t in method_sig.params), slot.readonly)
            params_cpp = self._dynamic_param_list(method_sig, decls)
            is_void = isinstance(method_sig.return_type, VoidType)
            ret_kw = "" if is_void else "return "
            # A const override reaches the conformer's const overload, the
            # one a readonly receiver would call; a const member function
            # does not make the ref adapter's `T&` member const.
            call_expr = self._dynamic_forward_call(
                method_sig, "std::as_const(inner)" if slot.readonly and not held
                else "inner", decls)
            # Covariant str: inner may return string_view but vtable returns string;
            # explicit construction handles the conversion.
            if is_str_type(method_sig.return_type):
                call_expr = f"std::string({call_expr})"
            if user_type_names and module_namespace:
                ret_cpp = self._qualify_user_types(ret_cpp, module_namespace, user_type_names)
                params_cpp = self._qualify_user_types(params_cpp, module_namespace, user_type_names)
            body = f"{ret_kw}{call_expr};"
            if const_impl_guard is not None and not const_qual:
                body = (f"if constexpr (std::is_const_v<{const_impl_guard}>) "
                        f"::tpy::unreachable_override(); else {body}")
            out.write(f"{INDENT}{ret_cpp} {method_sig.name}({params_cpp}){const_qual} override {{ {body} }}\n")

    @staticmethod
    def _qualify_user_types(cpp_str: str, module_namespace: str,
                            user_type_names: set[str]) -> str:
        """Prefix bare occurrences of ``user_type_names`` with ``module_namespace::``.

        Used for adapter override return/parameter types, which are rendered
        inside ``tpy::`` and cannot rely on either the user namespace's scope
        or (for generic protocols) the dependent base class's injected names.
        The lookbehind skips names that already follow ``::`` or another
        identifier character, leaving fully qualified or substring matches
        untouched.
        """
        import re
        for name in user_type_names:
            cpp_str = re.sub(
                rf'(?<![:\w]){re.escape(name)}(?!\w)',
                f'{module_namespace}::{name}',
                cpp_str,
            )
        return cpp_str

    def _dynamic_return_type(self, method_sig: MethodSignature) -> str:
        """C++ return type for a dynamic dispatch method."""
        if isinstance(method_sig.return_type, VoidType):
            return "void"
        return method_sig.return_type.to_cpp()

    def _dynamic_param_list(self, method_sig: MethodSignature,
                            decls: tuple[DeclaredParam, ...]) -> str:
        """C++ parameter list for a dynamic dispatch method (excluding self),
        a parameter readonly by declaration (`decls`, the slot's
        `declared_params`) const."""
        # Rendered from the core and the access, so both readonly spellings
        # render alike and a spelled `readonly[Callable]` is the plain one.
        return ", ".join(
            d.core.to_cpp_const_param(pname) if d.readonly else d.core.to_cpp_param(pname)
            for (pname, _), d in zip(method_sig.params, decls))

    def _dynamic_forward_call(self, method_sig: MethodSignature,
                              inner: str, decls: tuple[DeclaredParam, ...]) -> str:
        """Generate the forwarding call expression for an adapter method,
        on the conformer spelled ``inner``; each parameter is handed on as
        its declared core (`decls`, the slot's `declared_params`), so both
        readonly spellings forward alike."""
        arg_names = [forward_param(pname, d.core)
                     for (pname, _), d in zip(method_sig.params, decls)]
        args_str = ", ".join(arg_names)

        # Dunder methods with ::tpy:: free function equivalents
        if method_sig.name == "__len__":
            return f"::tpy::__len__({inner})"
        if method_sig.name == "__getitem__" and len(method_sig.params) == 1:
            return f"::tpy::__getitem__({inner}, {args_str})"
        if method_sig.name == "__setitem__" and len(method_sig.params) == 2:
            return f"::tpy::__setitem__({inner}, {args_str})"
        if (method_sig.name in DUNDER_TO_BINARY_OP
                and method_sig.name not in ("__floordiv__", "__rfloordiv__")
                and len(method_sig.params) == 1):
            # __floordiv__/__rfloordiv__ have no C++ `//`; forward via the method
            # call below (matches the sema DUNDER_CPP_TEMPLATES lowering) rather
            # than `/`, which would invoke __truediv__'s operator.
            cpp_op = DUNDER_TO_BINARY_OP[method_sig.name]
            return f"{inner} {cpp_op} {arg_names[0]}"

        return f"{inner}.{method_sig.name}({args_str})"

    def collect_record_types_from_type(self, typ: TpyType, result: set[str]) -> None:
        """Recursively collect all record type names from a type.

        Codegen iterates `TpyProtocol.methods` (parser AST, not rewritten by
        sema's `register_protocol`), so some NominalTypes here are still bare
        parser placeholders (no `_module_qname`, no TypeDef entry). For those,
        `is_user_record` is False; fall back to the record registry directly.

        `@builtin_type` records (e.g. `tpy.coro.Waker`) are included too: when
        they're TPy-defined in the current module, the forward-decl is
        required just like a plain user record. The emit step filters by
        `module_record_names`, so off-module builtin entries are dropped
        there harmlessly.
        """
        if isinstance(typ, NominalType) and not typ.is_protocol:
            if typ.is_user_record:
                result.add(typ.name)
            else:
                info = self.ctx.analyzer.registry.get_record(typ.name)
                if info is not None:
                    result.add(typ.name)
        for inner in typ.inner_types():
            self.collect_record_types_from_type(inner, result)

    def collect_type_args_of_bounded_records(
        self,
        typ: TpyType,
        records_by_name: dict[str, TpyRecord],
        result: set[str]
    ) -> None:
        """Collect record names used as type args to records with user-defined bounds.

        When a protocol references Container[Message] where Container has a user-defined
        protocol bound, C++ needs Message to be fully defined to check the constraint.
        Same placeholder-tolerance story as `collect_record_types_from_type` --
        accept either a resolved user-record NominalType or a bare placeholder
        whose name resolves to a non-builtin RecordInfo in the registry.
        """
        registry = self.ctx.analyzer.registry

        def is_user_record_nominal(t: TpyType) -> bool:
            if not isinstance(t, NominalType) or t.is_protocol:
                return False
            if t.is_user_record:
                return True
            info = registry.get_record(t.name)
            return info is not None and info.builtin_type_key is None

        if (isinstance(typ, NominalType) and typ.type_args
                and is_user_record_nominal(typ)):
            record = records_by_name.get(typ.name)
            if record and record.type_param_bounds:
                # Check if any bound is a user-defined protocol
                has_user_bound = any(
                    (pi := protocol_info_of(bound)) is None or pi.cpp_concept is None
                    for bound in record.type_param_bounds.values()
                )
                if has_user_bound:
                    # Collect all type args as needing early definition
                    for type_arg in typ.type_args:
                        if isinstance(type_arg, NominalType) and is_user_record_nominal(type_arg):
                            result.add(type_arg.name)

        # Recurse into inner types
        for inner in typ.inner_types():
            self.collect_type_args_of_bounded_records(inner, records_by_name, result)


def _size_convertible(ret: TpyType) -> bool:
    """Whether the C++ result of a `__len__` returning `ret` converts to
    `size_t` (`static_cast`, or BigInt's checked extractor)."""
    ret = unwrap_readonly(unwrap_own(ret))
    return (isinstance(ret, TypeParamRef) or is_primitive_type(ret)
            or is_any_int_type(ret) or is_enum_type(ret))
