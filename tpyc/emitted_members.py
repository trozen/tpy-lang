"""
The members a record's C++ declares, as sema and codegen both read them.

Signature-only facts (where a body can be defined, which receiver form a
member takes) decided once: codegen's placement plan and emitter, the
import-cycle gate (before body analysis) and sema's @dynamic slot check
walk the same list.
"""

from __future__ import annotations
from collections import namedtuple
from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable, Sequence, TypeVar

from .typesys import (
    TpyType, NominalType, OwnType, NONE,
    is_protocol_type, is_dyn_protocol, is_fn_type, OptionalType,
    ParamInfo, unwrap_readonly, unwrap_ref_type, protocol_param_alternatives,
    without_readonly, peel_param_wrappers,
)
from .parse import TpyFunction, TpyRecord
from .parse.nodes import DEL_HOOK, INIT_METHOD, MOVE_HOOK
from .type_def_registry import protocol_info_of

_M = TypeVar("_M")

# Unified protocol parameter info: name, list of protocol types (1+), nullable flag
ProtocolParamInfo = namedtuple('ProtocolParamInfo', ['name', 'protocols', 'has_none'])


def resolve_protocol_type(typ: TpyType) -> TpyType:
    """Resolve a type, setting is_protocol flag if it's actually a protocol.

    During parsing, some types may be classified as records when they're
    actually protocols (e.g., imported protocols). This fixes that for codegen.
    """
    if isinstance(typ, NominalType) and not typ.is_protocol:
        # Probe with the protocol flag set so `protocol_info_of`'s
        # qname-derived TypeDef lookup matches the authoritative
        # `{module}.{name}` key.
        probe = typ.with_protocol_flag(is_protocol=True)
        if protocol_info_of(probe) is not None:
            return probe
    return typ


def protocol_call_arity(params: Sequence[ParamInfo]) -> int:
    """The fewest arguments a C++ call through a protocol passes a
    conforming method whose protocol signature has `params`: a call through
    a protocol-typed receiver spells what its TPy call writes, at least
    the parameters the protocol method requires (those before its first
    default), so a conformer's further parameters rely on its
    declaration's defaults (`Compiler.short_calls`). The concept's
    requirement and the @dynamic adapter's forward pass every parameter."""
    return next((i for i, p in enumerate(params) if p.has_default),
                len(params))


def is_static_protocol_param(typ: TpyType) -> bool:
    """A static-protocol template parameter (`protocol_param_alternatives`
    with the codegen resolution): a bare protocol, `P | None` or a
    protocol union; never @dynamic, never a concrete frame struct."""
    return protocol_param_alternatives(typ, resolve_protocol_type) is not None


def dynamic_protocol_param(typ: TpyType) -> NominalType | None:
    """The `@dynamic` protocol a parameter adapts its argument to: bare,
    readonly, `Send` / `Sync` or nullable (`P | None`, taken by pointer);
    None for any other parameter."""
    unwrapped = peel_param_wrappers(typ)
    if isinstance(unwrapped, OptionalType):
        unwrapped = peel_param_wrappers(unwrapped.inner)
    resolved = resolve_protocol_type(unwrapped)
    if not is_protocol_type(resolved):
        return None
    info = protocol_info_of(resolved)
    return resolved if info is not None and info.is_dynamic else None  # type: ignore[return-value]


def static_protocol_params(
        params: list[tuple[str, TpyType]]) -> list[ProtocolParamInfo]:
    """Every static (non-@dynamic) protocol parameter of a signature:
    single protocols (bare or Optional) and protocol unions, each as
    ProtocolParamInfo(name, protocols, has_none). Reads signatures only, so
    the import-cycle gate can ask it before any body is analyzed."""
    result: list[ProtocolParamInfo] = []
    for pname, ptype in params:
        alts = protocol_param_alternatives(ptype, resolve_protocol_type)
        if alts is not None:
            result.append(ProtocolParamInfo(
                pname, [a for a in alts if a is not NONE], NONE in alts))
    return result


def signature_is_template(func: TpyFunction) -> bool:
    """Does `func`'s own signature render a C++ template head: declared type
    params, a static-protocol param (`T_<p>`) or an `Fn` param (`__F<i>`)?
    Signature-only, so codegen's placement and the import-cycle gate (which
    runs before body analysis) ask the same question."""
    if func.type_params:
        return True
    if static_protocol_params(func.params):
        return True
    return any(is_fn_type(pt) for _, pt in func.params)


def frame_struct_is_template(func: TpyFunction,
                             record_type_params: Sequence[str] = ()) -> bool:
    """Is the generator or coroutine struct of `func` a C++ template: its
    signature is (`signature_is_template`), its record is generic, or it
    takes a lexical capture (a genexpr's `F_<name>`)? The printer's head and
    every spelling of the struct's type ask this one question."""
    return (bool(record_type_params) or signature_is_template(func)
            or any(func.is_capture(pname) for pname, _ in func.params))


def protocol_return(return_type: TpyType) -> NominalType | None:
    """The protocol a return type renders through, or None. Unwraps
    Own[Protocol] so a consuming __iter__ returning Own[Iterator[T]] gets
    `auto` in C++; an abstract @dynamic P stays wrapped -- Own[P] lowers to
    std::unique_ptr<P> via OwnType.to_cpp(), and the protocol path would
    emit `P&` to a temporary."""
    unwrapped = unwrap_readonly(unwrap_ref_type(return_type))
    if (isinstance(unwrapped, OwnType) and is_protocol_type(unwrapped.wrapped)
            and not is_dyn_protocol(unwrapped.wrapped)):
        unwrapped = unwrapped.wrapped
    if is_protocol_type(unwrapped) and isinstance(unwrapped, NominalType):
        return unwrapped
    return None


def return_is_deduced(return_type: TpyType) -> bool:
    """The return renders `auto`: a non-@dynamic protocol return
    (`-> Iterator[T]`), whose C++ type is the return expression's."""
    proto = protocol_return(return_type)
    if proto is None:
        return False
    pi = protocol_info_of(proto)
    return not (pi and pi.is_dynamic)


@dataclass(frozen=True)
class MemberSignature:
    """What a member's signature says about where its body can be defined.
    ``template``: it has a C++ template head (its class's or its own), so
    the body must be visible wherever it is
    instantiated -- the header. ``deduced``: its return renders `auto`, which
    C++ needs before the member's first use. Signature-only: codegen's
    placement (`member_def`) and the import-cycle gate (which runs before
    body analysis) both read it."""
    template: bool
    deduced: bool


def member_signature(func: TpyFunction, *,
                     class_generic: bool) -> MemberSignature:
    """`MemberSignature` of a member of a class that is generic or not."""
    return MemberSignature(
        template=class_generic or signature_is_template(func),
        deduced=return_is_deduced(func.return_type))


_CTOR_DTOR_NAMES = (INIT_METHOD, DEL_HOOK, MOVE_HOOK)


class MemberKind(Enum):
    # A body emitted as itself (a `@dispatch` variant too).
    METHOD = auto()
    CTOR = auto()
    # `__del__` and its `__move__`: one partition.
    DESTRUCTOR = auto()
    # A generator / async method: declared in the struct, defined with its
    # frame.
    RESUMABLE = auto()
    # `@cpp_template`: no declaration, expanded at each call site -- a
    # use-site requirement rather than an emitted signature.
    EXPANDED = auto()


class RefQualifier(Enum):
    """The ref-qualifier of a member's receiver."""
    NONE = ""
    # A lending member of a clone family with a consuming member (the
    # borrowing half of a `self: auto_own[Self]` pair, the lending variant of
    # a `@dispatch` pair beside `self: Own[Self]`).
    LVALUE = "&"
    # A consuming member (`self: Own[Self]`, `auto_own`'s consuming half).
    RVALUE = "&&"


@dataclass(frozen=True)
class EmittedMember:
    """One member of a record's C++: ``func`` the def whose signature it
    declares and whose body it defines. ``ref`` is the receiver's
    ref-qualifier as emitted."""
    func: TpyFunction
    kind: MemberKind
    sig: MemberSignature
    ref: RefQualifier

    @property
    def variant(self) -> bool:
        """A member of an overload set: placed as a variant (`member_def`)."""
        return self.func.is_overload_stub

    @property
    def readonly(self) -> bool:
        """The receiver is const. Read when asked, since Phase 2's const
        inference settles `emits_const` after the import-cycle gate has
        built the members."""
        return self.func.emits_const and not self.func.is_staticmethod

    @property
    def receiver_suffix(self) -> str:
        """The receiver qualifiers a member's declaration and its
        out-of-class definition both spell (` const &`)."""
        return ((" const" if self.readonly else "")
                + (f" {self.ref.value}" if self.ref is not RefQualifier.NONE
                   else ""))


def clone_families(items: Sequence[_M],
                   params_key: Callable[[_M], tuple]) -> list[list[_M]]:
    """The variants of one method set grouped into clone families: members
    with the same parameters (`params_key`, `readonly` aside) that differ by
    receiver const-ness or consumption -- an `@auto_readonly` / `auto_own`
    pair, a lending / consuming `@dispatch` pair, the C++ overloads one name
    keeps apart by the receiver. In source order. Asked of the registered
    variants (frame names) and of a record's defs (receiver qualifiers)."""
    families: list[list[_M]] = []
    keys: list[tuple] = []
    for item in items:
        key = params_key(item)
        for i, k in enumerate(keys):
            if k == key and all(m.emits_const != item.emits_const
                                or m.is_consuming != item.is_consuming
                                for m in families[i]):
                families[i].append(item)
                break
        else:
            keys.append(key)
            families.append([item])
    return families


def _def_params_key(func: TpyFunction) -> tuple:
    kw = func.keyword_only_start
    return tuple((without_readonly(t), kw is not None and i >= kw)
                 for i, (_n, t) in enumerate(func.params))


def _ref_qualifier(func: TpyFunction,
                   family: list[TpyFunction]) -> RefQualifier:
    # A consuming member and the lending members of its clone family are
    # told apart by the receiver, a resumable member's factory included.
    if func.is_consuming:
        return RefQualifier.RVALUE
    if any(m.is_consuming for m in family):
        return RefQualifier.LVALUE
    return RefQualifier.NONE


def _member(func: TpyFunction, kind: MemberKind, sig: MemberSignature,
            family: 'list[TpyFunction] | None' = None) -> EmittedMember:
    return EmittedMember(func, kind, sig,
                         _ref_qualifier(func, family or [func]))


def record_emitted_members(record: TpyRecord) -> list[EmittedMember]:
    """Every member of a (non-native) record's C++ whose signature repeats a
    def's, with its signature facts. Signature-only: `member_def`'s
    ``small`` is the caller's to apply."""
    generic = bool(record.type_params)
    out: list[EmittedMember] = []
    by_name: dict[str, list[TpyFunction]] = {}
    for method in record.methods:
        by_name.setdefault(method.name, []).append(method)
    family_of: dict[int, list[TpyFunction]] = {
        id(m): fam for defs in by_name.values()
        for fam in clone_families(defs, _def_params_key) for m in fam}
    for method in record.methods:
        # The ctor and destructor family are entered once, below.
        if (method.name in _CTOR_DTOR_NAMES
                or (method.is_overload_stub and method.is_stub)):
            continue
        if method.is_generator or method.is_async:
            kind = MemberKind.RESUMABLE
        elif method.cpp_template is not None:
            kind = MemberKind.EXPANDED
        else:
            kind = MemberKind.METHOD
        out.append(_member(method, kind,
                           member_signature(method, class_generic=generic),
                           family_of.get(id(method))))
    init, del_, move = record.init_method, record.del_method, record.move_method
    if init is not None:
        out.append(_member(init, MemberKind.CTOR,
                           member_signature(init, class_generic=generic)))
    if del_ is not None:
        class_sig = MemberSignature(template=generic, deduced=False)
        out.extend(_member(h, MemberKind.DESTRUCTOR, class_sig)
                   for h in (del_, move) if h is not None)
    return out
