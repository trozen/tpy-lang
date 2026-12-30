"""
TurboPython Protocol Checking

Protocol conformance checking and method/field lookups.
"""

from __future__ import annotations
from enum import Enum
from typing import Any, Callable, Iterator, Mapping, NamedTuple, TYPE_CHECKING

import contextlib
import re
import dataclasses

from ..typesys import (
    call_result_form,
    same_class, record_owner, unwrap_value_own,
    bare_protocol_param, contains_self_type,
    TpyType, NominalType, TypeParamRef, SelfType, OwnType, ReadonlyType, RefType,
    MethodSignature, FunctionInfo, FieldInfo, RecordInfo, PropertyInfo, is_protocol_type,
    ListRepeatType, GenExprType, make_list, TupleType, OptionalType, UnionType, RecursiveAliasInstanceType, PtrType, IntLiteralType, FloatLiteralType, AnyType, AliasRef, NoneType, PendingListType, PendingContainerType, PendingNumType, UnknownElementType, BIGINT, FLOAT,
    impl_proto_matches_name, get_protocol_qname, unwrap_qualifiers,
    del_suppresses_default_ctor, is_void_like_type,
    unwrap_send_sync, unwrap_ref_type, unwrap_readonly, returns_cpp_reference_shape,
    readonly_receiver_may_run, requirement_whole_readonly,
    DeclaredParam, declared_param, declared_params, declared_param_takes,
    protocol_param_infos, is_lent_optional,
    is_dynamic_dispatch_inner, ptr_text_pointee, peel_slot,
)
from ..identity_map import IdentityMap
from ..compilation_context import get_current_compiler
from ..emitted_members import protocol_call_arity
from ..facts import FACT_CHECKS, check_trait_query
from ..parse import TpyExpr
from ..coercions import is_protocol_safe_coercion, is_protocol_type_arg_widening
from .arg_binding import BindReject, bind

if TYPE_CHECKING:
    from ..typesys import TypeRegistry, ProtocolInfo
    from .context import SemanticContext
    from .type_ops import TypeOperations
    from .arg_binding import CallSource

from tpyc import modules as builtin_modules
from ..modules import get_dunder_cpp_template
from ..modules.type_resolution import adapter_contract
from .. import qnames
from ..type_def_registry import (
    is_set, is_dict, is_array, is_span, is_list,
    is_fixed_int_type, is_big_int_type, is_char_type, is_str_category, is_bool_type,
    is_enum_type, is_int_enum_type, protocol_info_of, protocol_ancestor_at,
    protocol_effective_methods, protocol_effective_fields, type_param_subst,
    protocol_cache, protocol_mro, restate_signature,
    methods_at_reference,
)
from ..typesys import implicit_error_return, is_dyn_protocol, is_numeric_type, own_arg_is_identity, unwrap_own, without_own
from ..type_def_registry import type_def_of
from .dyn_erasure import record_inherits_dynamic
from .elem_paths import (
    ElemPath, leaves_at,
    step_hands_over_lent,
)
from .bound_check import find_method_class_param_bound_violation
# Re-exported until the THIR freeze lifts: a frozen module still imports
# it from here.
from .defining_module import defined_in_library  # noqa: F401
from .pending_num import leaves_as_numbers, number_forms
from .type_join import user_type_name
from .dyn_erasure import declares_dynamic_base, record_inherits_dynamic
from ..value_category import consuming_only


def dynamic_dispatch_type_conforms(
    check_type: TpyType, inner: TpyType,
    protocols: 'ProtocolChecker', registry: 'TypeRegistry',
) -> bool:
    """True if `check_type` can be the runtime type behind a @dynamic-dispatch
    source rooted at `inner`, so a dynamic_cast / match arm against it can
    succeed. When `inner` is a @dynamic protocol, conformance is C++ inheritance
    of the protocol base OR structural implementation (the latter sits behind
    the `P*` as an Adapter / RefAdapter); otherwise `check_type` must be a
    subclass-or-equal of the class root.

    Shared by isinstance (`CallAnalyzer._validate_polymorphic_subclass_dispatch`)
    and match (`MatchAnalyzer._resolve_polymorphic_pattern_type`) so both accept
    identical types; each caller keeps its own rejection diagnostic."""
    if not isinstance(check_type, NominalType):
        return False
    if is_protocol_type(inner):
        return (protocols.directly_implements_dynamic(check_type, inner)
                or protocols.type_conforms_to_protocol(check_type, inner))
    return registry.is_subclass_of_or_equal(check_type, inner)


def handle_payload_may_be(
    handle: TpyType, check_type: TpyType, type_ops: 'TypeOperations',
    protocols: 'ProtocolChecker', registry: 'TypeRegistry',
) -> bool:
    """True if `check_type` can be the object a `__deref__` handle holds
    (at any depth of the deref chain), though the handle itself is tested:
    the shape `isinstance(rc, Dog)` / `case Dog():` on an `Rc[Pet]` that
    always answers False and most likely meant `deref(rc)`."""
    seen: list[TpyType] = []
    current = unwrap_readonly(handle)
    while current not in seen:
        seen.append(current)
        target = type_ops.get_deref_target_type(current)
        if target is None:
            return False
        current = unwrap_readonly(target)
        if (registry.is_subclass_of_or_equal(current, check_type)
                or registry.is_subclass_of(check_type, current)):
            return True
        if (isinstance(current, NominalType)
                and is_dynamic_dispatch_inner(current, registry)
                and dynamic_dispatch_type_conforms(
                    check_type, current, protocols, registry)):
            return True
    return False


def protocol_methods(protocol_info: 'ProtocolInfo | None',
                     type_ops: 'TypeOperations | None' = None,
                     ) -> list[MethodSignature]:
    """The methods a protocol requires, its parents' included
    (`protocol_effective_methods`, Python's method resolution order). With
    `type_ops`, an inherited method's parent type parameters are
    substituted with the ancestor's type arguments, so a child of
    `Iterable[T]` sees `__iter__(self) -> Iterator[T]` in its own
    type-parameter scope."""
    if protocol_info is None:
        return []
    at = (None if type_ops is None else
          lambda methods, ancestor, info: at_reference(methods, ancestor, info, type_ops))
    return protocol_effective_methods(protocol_info, at)


@dataclasses.dataclass(frozen=True)
class VtableSlot:
    """The one virtual of a method name in a @dynamic protocol's C++ class:
    ``sig`` in the queried protocol's type-parameter scope, ``readonly`` its
    receiver form (const), ``owner`` the @dynamic protocol whose class
    declares it. ``combined``: the owner inherits the slot from two or more
    @dynamic parents and declares it again, so a call through its class
    names one member, not one per base."""
    sig: MethodSignature
    readonly: bool
    owner: 'ProtocolInfo' = dataclasses.field(compare=False, hash=False)
    combined: bool = False

    @property
    def name(self) -> str:
        return self.sig.name


# A protocol's or a record's virtuals, by method name, in declaration order.
Vtable = dict[str, VtableSlot]


@dataclasses.dataclass(frozen=True)
class SlotConflict:
    """Two @dynamic declarations of one method name that do not agree:
    ``first`` and ``second`` with the protocols declaring them, and what
    they disagree in."""
    first: VtableSlot
    second: VtableSlot
    aspect: str


def _slot_disagreement(a: VtableSlot, b: VtableSlot) -> str | None:
    """What two declarations of one slot disagree in, or None. Types are
    compared as the language sees them: the signatures are already
    substituted into one scope, a parameter as declared (`declared_param`:
    `@readonly` with `p: P` is `p: readonly[P]`), and `Own[...]` at a return
    does not count for a value type (`_return_modulo_own`); at a parameter
    it does."""
    if a.readonly != b.readonly:
        return "readonly-ness"
    if (declared_params((t for _, t in a.sig.params), a.readonly)
            != declared_params((t for _, t in b.sig.params), b.readonly)):
        return "parameter types"
    if _return_modulo_own(a.sig.return_type) != _return_modulo_own(b.sig.return_type):
        return "return type"
    return None


def _return_modulo_own(ret: TpyType) -> TpyType:
    """A declaration's return type without one `Own[...]` around a value
    type: a returned value is the caller's either way. Around a reference
    type, or a type parameter not known to be a value type, `Own` selects
    the by-value virtual over the reference one, so it stays and the two
    declarations disagree."""
    return unwrap_value_own(unwrap_ref_type(ret))


def _plain_side(slots: list[VtableSlot]) -> VtableSlot:
    """The declaration a combined slot keeps: the first without `Own[...]`
    at the return, else the first. Slots agree modulo `Own` only around a
    value type, where the virtual's C++ is the same either way, so the
    choice is independent of parent order."""
    for slot in slots:
        if not isinstance(unwrap_ref_type(slot.sig.return_type), OwnType):
            return slot
    return slots[0]


def merge_vtables(sources: 'list[Vtable]', own: 'Vtable | None' = None,
                  combiner: 'ProtocolInfo | None' = None,
                  ) -> tuple[Vtable, SlotConflict | None]:
    """One slot per name over ``own`` (the combiner's own declarations) and
    the inherited ``sources``, with the first disagreement found. A name
    only ``own`` declares is the combiner's; one a single source has is
    that source's slot, a redeclaration in ``own`` naming it; one two or
    more sources have is declared again by ``combiner`` (``combined``),
    when there is one -- a record's class resolves it through its own
    override -- with the plain side's signature (`_plain_side`)."""
    own = own or {}
    decls: dict[str, list[VtableSlot]] = {name: [slot] for name, slot in own.items()}
    inherited: dict[str, list[VtableSlot]] = {}
    for source in sources:
        for name, slot in source.items():
            decls.setdefault(name, []).append(slot)
            inherited.setdefault(name, []).append(slot)
    conflict: SlotConflict | None = None
    out: Vtable = {}
    for name, slots in decls.items():
        for other in slots[1:]:
            aspect = _slot_disagreement(slots[0], other)
            if aspect is not None and conflict is None:
                conflict = SlotConflict(slots[0], other, aspect)
        from_parents = inherited.get(name, [])
        if not from_parents:
            out[name] = slots[0]
        elif len(from_parents) == 1:
            out[name] = from_parents[0]
        elif combiner is None:
            out[name] = _plain_side(from_parents)
        else:
            kept = _plain_side(slots)
            out[name] = VtableSlot(kept.sig, kept.readonly, combiner,
                                   combined=True)
    return out, conflict


def at_reference(members: 'Vtable | list[MethodSignature]', parent: NominalType,
                 parent_info: 'ProtocolInfo | RecordInfo',
                 type_ops: 'TypeOperations') -> 'Vtable | list[MethodSignature]':
    """A parent's ``members`` -- its vtable or its method list, in the
    parent's type-parameter scope -- substituted at its inheritance
    reference ``parent``: `Base[int32]` turns `get(self) -> T` into
    `get(self) -> int32`."""
    if not isinstance(members, dict):
        return methods_at_reference(members, parent, parent_info,
                                    type_ops.substitute_types)
    subst = type_param_subst(parent, parent_info)
    if not subst:
        return members
    return {name: dataclasses.replace(
                slot, sig=restate_signature(slot.sig, subst, type_ops.substitute_types))
            for name, slot in members.items()}


def dynamic_vtable(protocol_info: 'ProtocolInfo',
                   type_ops: 'TypeOperations',
                   parent_vtable: 'Callable[[ProtocolInfo], Vtable]',
                   parent_methods: 'Callable[[ProtocolInfo], list[MethodSignature]]',
                   ) -> tuple[Vtable, SlotConflict | None]:
    """The virtuals of @dynamic `protocol_info`'s C++ class, inherited ones
    included, one per method name, built from its parents' vtables
    (``parent_vtable``, substituted at the parent reference), its plain
    parents' methods (``parent_methods``) and its own declarations, with
    the first pair of them that disagrees. A plain (non-dynamic) protocol
    declares no slot: in a @dynamic child its methods fold into the
    child's own, shadowed by a same-named redeclaration, and only where no
    @dynamic parent has the name; a plain child passes on only the slots
    its @dynamic ancestors declare. Either way every @dynamic declaration
    of a name the protocol combines must agree in parameter types, return
    type and readonly-ness, and so must every effective member reaching
    one of those slots without declaring one (a plain protocol's
    redeclaration, a plain parent's method ahead in the MRO)."""
    own: Vtable = {}
    for sig in (protocol_info.methods if protocol_info.is_dynamic else ()):
        own[sig.name] = VtableSlot(sig, requirement_whole_readonly(sig, protocol_info),
                                   protocol_info)
    sources: list[Vtable] = []
    folded: list[MethodSignature] = []
    for parent in protocol_info.parent_protocols:
        parent_info = protocol_info_of(parent)
        if parent_info is None:
            continue
        if parent_info.is_dynamic or not protocol_info.is_dynamic:
            sources.append(at_reference(
                parent_vtable(parent_info), parent, parent_info, type_ops))
        else:
            folded.extend(at_reference(
                parent_methods(parent_info), parent, parent_info, type_ops))
    dynamic_names = {name for source in sources for name in source}
    declared = set(own)
    for sig in folded:
        if sig.name not in own and sig.name not in dynamic_names:
            own[sig.name] = VtableSlot(sig, requirement_whole_readonly(sig, protocol_info),
                                       protocol_info)
    out, conflict = merge_vtables(sources, own,
                                  protocol_info if protocol_info.is_dynamic else None)
    # An effective member reaching an inherited slot without declaring one
    # -- a plain protocol's redeclaration, a plain parent's method ahead of
    # a @dynamic one in the MRO -- runs through that slot's virtual, so it
    # is held to the slot exactly too.
    for sig in parent_methods(protocol_info):
        if sig.name in declared:
            continue
        slot = out.get(sig.name) if sig.name in dynamic_names else None
        # The slot's own declaration carries its owner's readonly-ness.
        if conflict is not None or slot is None or sig == slot.sig:
            continue
        candidate = VtableSlot(sig, requirement_whole_readonly(sig, protocol_info),
                               protocol_info)
        aspect = _slot_disagreement(slot, candidate)
        if aspect is not None:
            conflict = SlotConflict(slot, candidate, aspect)
    return out, conflict


def runs_as_step_member(fi: FunctionInfo) -> bool:
    """An `__iter__` / `__next__` overload iteration may run on a borrowed
    receiver: not consuming, callable with no argument (every parameter
    defaulted, keyword-only ones included)."""
    return not fi.is_consuming and all(
        p.has_default or p.is_variadic or p.is_kwargs for p in fi.params)


def _own_peeled_args(t: TpyType) -> TpyType:
    """A returned record iterator `t` at its type arguments with their
    `Own` peeled at every depth: only the iterator's own declaration hands
    a step over, so `SpanIter[Own[Cell]]` and
    `Holder[tuple[Own[Cell], int32]]` still lend their `Cell`. A class TPy
    emits is instantiated at its `Own[X]` argument (`own_arg_is_identity`):
    its declaration at that argument is the one that hands over."""
    if not isinstance(t, NominalType) or is_protocol_type(t):
        return t
    if own_arg_is_identity(type_def_of(t)):
        return t
    return without_own(t)


def _own_arg_dynamic_adapter(actual: TpyType, protocol: NominalType,
                             registry) -> bool:
    """`actual` is a class TPy emits at a non-plain `Own[X]` type argument
    conforming to the @dynamic `protocol` structurally -- through an
    adapter, which forwards the members at the lent form, so it is refused
    (BUGS.md#dynamic-adapter-own-type-arg-refused). A class declaring the
    protocol as its base is the protocol's subclass and takes none."""
    bare = unwrap_readonly(actual) if isinstance(actual, TpyType) else actual
    return (is_dyn_protocol(protocol) and isinstance(bare, NominalType)
            and own_arg_is_identity(type_def_of(bare))
            and any(isinstance(a, OwnType) and not a.is_plain()
                    for a in bare.type_args)
            and not record_inherits_dynamic(bare, protocol, registry))


def readonly_fill_note(facts: list[str]) -> str:
    """': <facts>' a refusal appends for the `readonly_fill_facts` it
    gathered, de-duplicated; "" when there are none."""
    return f": {'; '.join(dict.fromkeys(facts))}" if facts else ""


def readonly_requirement_hint(owner: str, member: FunctionInfo,
                              protocol: str, library: bool = False, *,
                              remedy: bool = True,
                              receiver: bool = False) -> str:
    """Why `member` of `owner` does not fill the `@readonly` requirement of
    its name in `protocol`, and with `remedy` the declaration to edit -- for
    a `library` member the user cannot edit, the user-side lever. The
    member is named by the class that defines it, which an inherited one is
    not. A refusal that cannot tell whether the edit would make it pass
    states the fact alone (`remedy` False)."""
    definer = member.root.owning_type_qname
    name = f"{definer.rsplit('.', 1)[-1] if definer else owner}.{member.name}"
    if receiver:
        # A readonly argument meets the bound through what a readonly
        # receiver may run, as the concrete call on it does.
        decl = member.root.body or member.root.declaration
        if decl is not None and decl.readonly_opt_out:
            return (f"'{name}' is declared @readonly(False) and so does not "
                    f"run on a readonly '{owner}'")
        fact = f"'{name}' is not declared readonly"
        if library:
            return fact + (f" -- take a mutable '{owner}'" if remedy else "")
        return fact + (" -- if it does not write self, mark it '@readonly'"
                       if remedy else "")
    head = f"'{owner}' fills the @readonly '{member.name}' of '{protocol}' with"
    if library:
        fact = (f"{head} library method '{name}', which is not declared "
                f"readonly")
        return fact + (f" -- take '{owner}' itself, or a protocol whose "
                       f"'{member.name}' is not @readonly" if remedy else "")
    decl = member.root.body or member.root.declaration
    if decl is not None and decl.readonly_opt_out:
        return (f"{head} '{name}', which is declared @readonly(False) and so "
                f"does not run on a readonly '{owner}'")
    if member.root.auto_readonly_params_resolved:
        # `self: readonly[Self]` or an `@auto_readonly` pair: its parameters
        # keep their own access, so `@readonly` is not the lever.
        fact = (f"'{name}' takes only its receiver readonly, where the "
                f"@readonly '{member.name}' of '{protocol}' promises every "
                f"operand unwritten")
        return fact + (" -- declare its parameters readonly" if remedy else "")
    fact = f"{head} a plain method"
    if not remedy:
        return fact
    if not member.params_readonly_as_declared:
        # `@readonly` makes the parameters readonly too, as the requirement
        # promises them.
        return (f"{fact} -- if it writes neither self nor its parameters, "
                f"declare '{name}' @readonly")
    return f"{fact} -- if it does not write self, declare '{name}' @readonly"


def readonly_receiver_of(t: TpyType) -> TpyType | None:
    """The reference type `t` reads through a readonly reference, or None:
    a readonly value-type argument is a copy, whose members cannot reach
    the caller's object."""
    inner = unwrap_ref_type(t)
    if not isinstance(inner, ReadonlyType):
        return None
    bare = unwrap_qualifiers(inner)
    return None if bare.is_value_type() else bare


def _meets_readonly(member: FunctionInfo) -> bool:
    """Whether `member` meets a readonly requirement, which promises every
    operand unwritten: a whole-callable promise (`@pure`, `@readonly`), or
    a receiver-only one (`auto_readonly_params_resolved`) whose parameters
    each already are what `@readonly` would make them
    (`param_readonly_as_declared`). `@pure` protects every operand in
    both halves of a pair."""
    return member.declares_whole_readonly or (
        member.declares_readonly_receiver
        and member.params_readonly_as_declared)


def protocol_is_const(protocol_info: 'ProtocolInfo | None') -> bool:
    """Nothing called through the protocol writes the object: the protocol
    is `@readonly`, or every method it requires is."""
    if protocol_info is None:
        return False
    if protocol_info.is_readonly:
        return True
    methods = protocol_methods(protocol_info)
    return bool(methods) and all(m.is_readonly for m in methods)


def is_runtime_checkable(protocol_info: 'ProtocolInfo') -> bool:
    """The protocol or one of its protocol ancestors is declared
    @runtime_checkable; CPython passes the flag down to sub-protocols.

    Walked at query time rather than read from `transitive_supertypes`:
    that closure misses an import-cycle peer's parents
    (BUGS.md#protocol-closure-misses-cycle-peer-parents)."""
    seen: set[str] = set()
    stack = [protocol_info]
    while stack:
        info = stack.pop()
        qname = info.qualified_name()
        if qname in seen:
            continue
        seen.add(qname)
        if info.is_runtime_checkable:
            return True
        for parent in info.parent_protocols:
            parent_info = protocol_info_of(parent)
            if parent_info is not None:
                stack.append(parent_info)
    return False


def record_extends_any(actual: TpyType, protocol_name: str, registry: 'TypeRegistry') -> bool:
    """Check if a type extends any variant of a protocol (ignoring type args).

    Standalone utility for callers without ProtocolChecker access.
    Checks both implemented_protocols (user records) and extends_protocols (builtins).
    """
    record_info = registry.get_record_for_type(actual)
    if record_info is None:
        return False
    target_qname = get_protocol_qname(protocol_name)
    for impl_proto in record_info.implemented_protocols:
        if impl_proto_matches_name(impl_proto, protocol_name, target_qname):
            return True
    # Extends strings are unqualified (only set on builtin types)
    for ext in record_info.extends_protocols:
        match = re.match(r"(\w+)(?:\[.+\])?$", ext)
        if match and match.group(1) == protocol_name:
            return True
    return False


def _alias_body(t: RecursiveAliasInstanceType) -> tuple[TpyType, ...] | None:
    body = t.substituted_body()
    return None if body is t else (body,)


def _ptr_text_parts(t: PtrType) -> tuple[TpyType, ...] | None:
    pointee = ptr_text_pointee(t)
    return None if pointee is None else (pointee,)


_TEXT = frozenset({qnames.STRINGABLE, qnames.REPRESENTABLE})
STRINGABLE_PROTOCOL = NominalType("Stringable", is_protocol=True)
REPRESENTABLE_PROTOCOL = NominalType("Representable", is_protocol=True)
_TEXT_PROTOCOLS = {qnames.STRINGABLE: STRINGABLE_PROTOCOL, qnames.REPRESENTABLE: REPRESENTABLE_PROTOCOL}


# Composite types whose conformance to a protocol is their parts'
# conformance: (kind, protocol qnames, parts, the protocol the parts are
# asked -- None for the same one). This is the bound's question (and a
# ValueType field's); the copy gates still ask is_value_type(), so a
# union of reference tuples copies unwarned there
# (BUGS.md#union-of-reference-tuples-copy-silent).
_PART_WISE: tuple[tuple[type, frozenset[str],
                        Callable[[Any], tuple[TpyType, ...] | None],
                        str | None], ...] = (
    # std::tuple's hash, `<`, `==` and copy are elementwise.
    (TupleType, frozenset({qnames.HASHABLE, qnames.COMPARABLE,
                           qnames.EQUATABLE, qnames.VALUE_TYPE}),
     lambda t: t.element_types, None),
    # A tuple's text, str() and repr() alike, is its elements' repr().
    (TupleType, _TEXT, lambda t: t.element_types, qnames.REPRESENTABLE),
    # Copying a union or Optional copies the alternative it holds, and
    # comparing two compares the alternatives they hold (by value across
    # alternatives, `::tpy::Union`'s rule; None equals only None); Hashable /
    # Comparable over one keep the answer of the arms below. Their text is
    # the held alternative's (`::tpy::__str__` / `repr_of` visit it).
    (UnionType, frozenset({qnames.VALUE_TYPE, qnames.EQUATABLE}) | _TEXT,
     lambda t: t.members, None),
    (OptionalType, frozenset({qnames.VALUE_TYPE, qnames.EQUATABLE}) | _TEXT,
     lambda t: (t.inner,), None),
    # A generic recursive alias holds its body under the instance's arguments.
    (RecursiveAliasInstanceType,
     frozenset({qnames.VALUE_TYPE, qnames.EQUATABLE}) | _TEXT, _alias_body,
     None),
    # A Ptr renders its pointee (None when null); one with no pointee to
    # render is no part-wise composite and conforms by its own methods,
    # which have no text.
    (PtrType, _TEXT, _ptr_text_parts, None),
)


def _part_wise_parts(actual: TpyType, protocol_qname: str | None,
                     ) -> tuple[tuple[TpyType, ...], str] | None:
    """The parts `actual` conforms to `protocol_qname` through, with the
    protocol each part is asked; None when it is no part-wise composite of
    that protocol."""
    for kind, protocol_qnames, parts, part_protocol in _PART_WISE:
        if isinstance(actual, kind) and protocol_qname in protocol_qnames:
            found = parts(actual)
            if found is None:
                return None
            return found, part_protocol or protocol_qname
    return None


def text_leaves(t: TpyType) -> Iterator[TpyType]:
    """The types whose own text a value of type `t` renders as: what a
    union, an Optional, a recursive alias or a Ptr holds (None renders
    "None"), `t` itself for anything else -- a tuple's text is its own,
    built of its elements' repr()."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    part_wise = _part_wise_parts(t, qnames.STRINGABLE)
    if part_wise is None or part_wise[1] != qnames.STRINGABLE:
        yield t
        return
    for part in part_wise[0]:
        yield from text_leaves(part)


def _conformance_reference_paths(et: TpyType, path: ElemPath
                                 ) -> frozenset[ElemPath]:
    """`paths_at` for the conformance step rule: a type parameter bounded
    `ValueType` is a value leaf here, its copy being unobservable, though
    the lowering reads every open parameter as a reference
    (`is_reference_leaf`)."""
    return frozenset(p for p, e in leaves_at(et, path)
                     if not peel_slot(e).is_value_type())


class _MethodRequirement(NamedTuple):
    """One method a structural protocol requires of a type, substituted at
    it: name, parameters, return type, whether it must be readonly."""
    name: str
    params: list[ParamInfo]
    return_type: TpyType
    readonly: bool


class ProtocolConformanceKind(Enum):
    """How a type conforms to a protocol.

    EXPLICIT: declared ``extends`` / ``implemented_protocols``, protocol-to-protocol
    inheritance, or a compiler-intrinsic short-circuit (GenExpr
    satisfying Iterable, Enum satisfying Hashable/Comparable/Equatable,
    ValueType, Default, etc.). All of these represent intentional conformance
    rather than an accidental method-set match.

    STRUCTURAL: conformance proved only by walking the protocol's required
    methods/fields and checking that ``actual`` has a matching signature for
    each. Used as overload-resolution specificity signal -- explicit beats
    structural when both match.
    """
    EXPLICIT = "explicit"
    STRUCTURAL = "structural"


RequirementBinding = tuple[list[tuple[str, TpyType]], TpyType, "str | None",
                           list, int, "int | None"]


def _requirement_as_written(protocol: NominalType, method_name: str,
                            ) -> 'tuple[ProtocolInfo, MethodSignature] | None':
    """The protocol along `protocol`'s method resolution order that
    declares `method_name`, and its declaration there, nothing
    substituted."""
    info = protocol_info_of(protocol)
    if info is None:
        return None
    for owner in (info, *map(protocol_info_of, protocol_mro(info))):
        if owner is None:
            continue
        for m in owner.methods:
            if m.name == method_name:
                return owner, m
    return None


def undeclared_requirement_params(protocol: NominalType,
                                  method_name: str) -> frozenset[str]:
    """The parameters of `protocol`'s requirement `method_name` that hold
    an Optional class by pointer at the protocol's type arguments only, not
    as declared (`FunctionInfo._undeclared_params`)."""
    written = _requirement_as_written(protocol, method_name)
    return frozenset() if written is None else frozenset(
        n for n, t in written[1].params if not is_lent_optional(t))


def requirement_view(root: FunctionInfo,
                     bound: RequirementBinding) -> FunctionInfo:
    """A call's view of protocol requirement `root`
    (`ProtocolChecker.requirement_root`) at its bound signature: fresh
    parameters, every declaration fact read off the root."""
    return _requirement_info(root.name, bound,
                             declared_readonly=root.declared_readonly,
                             error_return_type=root.error_return_type,
                             declaring_module=root.declaring_module,
                             canonical_fi=root)


def _requirement_info(name: str, bound: RequirementBinding, *,
                      declared_readonly: bool,
                      error_return_type: str | None,
                      declaring_module: str | None,
                      canonical_fi: FunctionInfo | None = None,
                      undeclared_params: 'frozenset[str]' = frozenset()
                      ) -> FunctionInfo:
    """A protocol requirement's FunctionInfo at its bound signature, with
    fresh parameters: the root, or (`canonical_fi`) a call's view of it."""
    raw_params, return_type, cpp_template, defaults, n_posonly, kw_start = bound
    return FunctionInfo(
        name=name,
        params=protocol_param_infos(raw_params, defaults, n_posonly, kw_start),
        return_type=return_type, is_method=True,
        declared_readonly=declared_readonly,
        cpp_template=cpp_template,
        error_return_type=error_return_type,
        declaring_module=declaring_module,
        canonical_fi=canonical_fi,
        _undeclared_params=undeclared_params,
    )


class ProtocolChecker:
    """Protocol conformance checking and method/field lookups."""

    def __init__(self, ctx: SemanticContext, type_ops: TypeOperations):
        self.ctx = ctx
        self.type_ops = type_ops
        # (actual, protocol) pairs currently being checked -- breaks the
        # otherwise-unbounded recursion when a protocol references itself
        # (directly or mutually) in a method signature.
        self._conformance_in_progress: set[tuple[TpyType, NominalType]] = set()
        # Inside a diagnostic's question (`_ignoring_undeclared_readonly`).
        self._ignoring_undeclared = False
        # The type a bound check reads through a readonly receiver
        # (`satisfies_bound`): its members count only where a readonly
        # receiver may run them.
        self._readonly_receiver: TpyType | None = None
        # Set once every module of this one's import component has
        # registered its declarations: before that a cycle peer's protocol
        # may still be an empty skeleton, so a vtable is computed uncached.
        self.declarations_settled = False
        self._protocol_vtables: dict[str, tuple[Vtable, SlotConflict | None]] = {}
        self._vtables_in_progress: set[str] = set()
        self._record_vtables: IdentityMap[
            RecordInfo, tuple[Vtable, SlotConflict | None]] = IdentityMap()

    def type_conforms_to_protocol(self, actual: TpyType, protocol: NominalType) -> bool:
        """Check if actual type conforms to a protocol.

        Thin bool wrapper over ``classify_protocol_conformance``; see there for
        the two conformance mechanisms (explicit / structural) and how generic
        protocols and Self are handled.
        """
        if FACT_CHECKS:
            check_trait_query(f"conformance to '{protocol}'")
        return self.classify_protocol_conformance(actual, protocol) is not None

    def directly_implements_dynamic(self, concrete: TpyType, protocol: NominalType) -> bool:
        """True iff `concrete`'s emitted struct C++-inherits the @dynamic
        protocol base, itself or through a base class, so it binds to the
        protocol without an Adapter.

        Delegates to `record_inherits_dynamic` (one verdict, no drift).
        Called from the call-analysis path when deciding whether a
        structural conformer of a @dynamic bound needs Adapter substitution
        at codegen (see `TpyCall.representational_subst_params`).
        """
        return record_inherits_dynamic(concrete, protocol, self.ctx.registry)

    def converts_to_dynamic_base(self, concrete: TpyType,
                                 protocol: NominalType) -> bool:
        """True iff `concrete`'s C++ type converts to the @dynamic protocol
        base. A covariant wrapper (`Box[Dog]` into `Box[Speaker]`) converts
        through a constructor that requires `std::is_base_of_v`, so a
        structural conformer, which the lowering adapts instead, must be
        refused here rather than by the C++ compiler; a native record whose
        binding declares the base (`BaseException` -> `::tpy::Throwable`)
        satisfies it, though `directly_implements_dynamic` still adapts it."""
        return declares_dynamic_base(concrete, protocol, self.ctx.registry)

    def satisfies_bound(self, actual: TpyType, bound: TpyType,
                        subst: 'Mapping[str, TpyType | int] | None' = None,
                        ) -> bool:
        """Does type argument `actual` satisfy a type-parameter `bound`?

        The one bound predicate: every site that asks whether a type argument
        meets its parameter's bound asks it here. `subst` is the call's or
        instantiation's substitution, which resolves a bound naming another
        type parameter (`U: T`, `T: Proto[R]`) first (`substituted_bound`).

        A protocol bound (`T: Comparable`) uses structural conformance -- a
        capability assertion. A class bound (`U: Animal`) or a type-param bound
        (`U: T`) is a subtype assertion checked by nominal inheritance; that
        subtyping is what backs the `Ptr[U] -> Ptr[Bound]` pointer upcast (see
        CompatibilityChecker._is_representational_subtype).

        A type argument `Own[X]` instantiates the generic owning `X`; the
        bound constrains the type, so it is asked of `X` -- on both sides, as
        a substituted `U: T` at `T = Own[X]` names it too -- as the C++
        concepts test `storage_t<T>`. A part whose numbers are not decided
        yet meets the bound as every width it may settle to does.
        """
        actual = leaves_as_numbers(unwrap_own(actual))
        bound = self.substituted_bound(bound, subst)
        if is_protocol_type(bound):
            receiver = readonly_receiver_of(actual)
            if receiver is not None:
                with self.at_readonly_receiver(receiver):
                    return self.type_conforms_to_protocol(actual, bound)
            return self.type_conforms_to_protocol(actual, bound)
        if isinstance(bound, TypeParamRef):
            # Unsubstituted bound (a sibling/enclosing type param that wasn't
            # resolved to a concrete type at this site). Identity is all that
            # is provable here.
            return actual == bound
        # A class bound, user record or builtin (`U: dict[str, int32]`).
        return actual == bound or self.ctx.registry.is_subclass_of(actual, bound)

    @contextlib.contextmanager
    def at_readonly_receiver(self, receiver: TpyType) -> Iterator[None]:
        """Conformance of `receiver` read through a readonly reference: a
        method requirement is met only by a member a readonly receiver may
        run (`readonly_receiver_may_run`), as the concrete twin's call on a
        `readonly[C]` is. The signature is the contract: a member not
        declared readonly does not meet it, whatever its body does."""
        saved = self._readonly_receiver
        self._readonly_receiver = receiver
        try:
            yield
        finally:
            self._readonly_receiver = saved

    def substituted_bound(self, bound: TpyType,
                          subst: 'Mapping[str, TpyType | int] | None' = None,
                          ) -> TpyType:
        """`bound` at `subst`, as `satisfies_bound` asks it."""
        if subst:
            bound = self.type_ops.substitute_type_params(bound, dict(subst))
        return unwrap_own(bound)

    def classify_protocol_conformance(
        self, actual: TpyType, protocol: NominalType,
    ) -> ProtocolConformanceKind | None:
        """Cycle-guarded wrapper over the conformance classifier.

        A protocol that references itself in a method signature (directly,
        or mutually through another protocol) re-asks the same (actual,
        protocol) question mid-walk. Coinductive answer: the cycle itself
        cannot refute conformance, so the in-progress pair counts as
        conforming; any genuine mismatch still fails on the outer walk.
        """
        # Keyed on the type objects themselves (frozen, qname-aware hash/eq),
        # so a delegation arm re-asking with a different type (FloatLiteralType
        # -> float, unwrap of Own/readonly) is never mistaken for a cycle, and
        # same-short-name protocols from different modules cannot collide.
        key = (actual, protocol)
        if key in self._conformance_in_progress:
            return ProtocolConformanceKind.STRUCTURAL
        self._conformance_in_progress.add(key)
        try:
            kind = self._classify_protocol_conformance(actual, protocol)
        finally:
            self._conformance_in_progress.discard(key)
        if kind is not None and not self.ctx.trial_depth:
            self._record_short_calls(actual, protocol)
        return kind

    def _record_short_calls(self, actual: TpyType,
                            protocol: NominalType) -> None:
        """Record, once per class and protocol, each method of user class
        `actual` that a C++ call through `protocol` passes fewer arguments
        than it declares (`protocol_call_arity`) with a default past them
        (`Compiler.short_calls`): codegen checks its declaration writes
        those defaults."""
        if (not isinstance(actual, NominalType) or not actual.is_user_record
                or is_protocol_type(actual)):
            return
        compiler = get_current_compiler()
        key = (actual, protocol)
        if compiler is None or key in compiler.short_calls_seen:
            return
        compiler.short_calls_seen.add(key)
        protocol_info = protocol_info_of(protocol)
        requirements = (self._method_requirements(actual, protocol,
                                                  protocol_info)
                        if protocol_info is not None else None)
        for req in requirements or ():
            arity = protocol_call_arity(req.params)
            for fi in self._matching_overloads(actual, req):
                root = fi.root
                if root.body is not None and any(
                        p.default_expr is not None
                        for p in root.params[arity:]):
                    compiler.short_calls.setdefault(root.body, []).append(
                        (arity, protocol.name))

    def _classify_protocol_conformance(
        self, actual: TpyType, protocol: NominalType,
    ) -> ProtocolConformanceKind | None:
        """Check if actual type conforms to a protocol and return how.

        Two conformance mechanisms work in parallel:
        1. Explicit extends: type declares extends=["Protocol[T]"]
        2. Structural: type has all methods required by the protocol

        For marker protocols (no methods/fields), only explicit extends works.
        For protocols with methods, either mechanism suffices.

        For generic protocols like Sequence[int32]:
        - Build type substitution map: {"T": int32}
        - Resolve each method signature with substitutions
        - Check if actual type has the resolved methods

        For Self type in protocols:
        - Self is substituted with the actual type being checked
        - e.g., checking int32 against Addable with __add__(Self) -> Self
          expects __add__(int32) -> int32

        Returns EXPLICIT for compiler-intrinsic matches (e.g. Enum<->Hashable,
        GenExpr<->Iterable, Tuple<->Hashable/Comparable/Equatable,
        bounded-TypeParamRef shortcuts) and for declared ``extends`` /
        protocol-to-protocol inheritance.
        Returns STRUCTURAL only when the method/field walk at the tail is the
        sole path that succeeded. Returns None when actual does not conform.
        """
        if _own_arg_dynamic_adapter(actual, protocol, self.ctx.registry):
            return None
        composite = protocol_info_of(protocol)
        if (composite is not None and composite.parent_protocols
                and not composite.methods and not composite.fields
                and composite.cpp_concept is None and not composite.type_params):
            # A protocol with no members of its own is the intersection of
            # its parents, and each parent decides by its own rule (a
            # marker's, a tuple's elementwise one) -- a structural walk over
            # the inherited methods would skip those rules.
            kinds = [self.classify_protocol_conformance(actual, parent)
                     for parent in composite.parent_protocols]
            if any(kind is None for kind in kinds):
                return None
            return (ProtocolConformanceKind.STRUCTURAL
                    if ProtocolConformanceKind.STRUCTURAL in kinds
                    else ProtocolConformanceKind.EXPLICIT)

        # Send / Sync conformance is the type's own derived trait. Checked
        # before the qualifier unwrap below: Own[T] / readonly[T] / Send[T]
        # have their own Send/Sync answers distinct from bare T's.
        if protocol.name in ("Send", "Sync"):
            qname = protocol.qualified_name()
            if qname in qnames.SEMA_ONLY_MARKER_PROTOCOLS:
                # A type parameter bounded by this marker satisfies the marker
                # bound by reflexive forward-conformance: the bound guarantees
                # the substituted type is Send/Sync (so `inner[T](x)` inside
                # `outer[T: Send]` is valid). Exact-qname match only -- unlike
                # the protocol arm below, this does not follow a marker's
                # sub-protocols (none exist); revisit if the hierarchy grows.
                if isinstance(actual, TypeParamRef):
                    abound = self.type_ops.get_type_param_bound(actual)
                    return (ProtocolConformanceKind.EXPLICIT
                            if abound is not None
                            and abound.qualified_name() == qname else None)
                send = qname == qnames.SEND
                return (ProtocolConformanceKind.EXPLICIT
                        if (actual.is_send() if send else actual.is_sync())
                        else None)

        # Unwrap ownership/const/ref wrappers -- readonly[T], Own[T], Ref[T]
        # conform to any protocol that T conforms to.
        unwrapped = unwrap_qualifiers(actual)
        if unwrapped is not actual:
            # Own[T] hands T over by value, so it is no reference type
            # although T is.
            if (protocol.qualified_name() == qnames.REFERENCE_TYPE
                    and isinstance(unwrap_readonly(unwrap_ref_type(
                        unwrap_send_sync(actual))), OwnType)):
                return None
            return self.classify_protocol_conformance(unwrapped, protocol)

        # IntLiteralType: check if default int type conforms
        if isinstance(actual, IntLiteralType):
            return self.classify_protocol_conformance(BIGINT, protocol)
        # FloatLiteralType: check if float64 conforms
        if isinstance(actual, FloatLiteralType):
            return self.classify_protocol_conformance(FLOAT, protocol)

        # A number whose type is not decided yet: a parameter it reaches open
        # says nothing about that type (`leaves_open`), so any one answers.
        if isinstance(actual, PendingNumType):
            return self.classify_protocol_conformance(
                leaves_as_numbers(actual), protocol)

        # PendingListType: delegate to list[T] (resolves to list or Array, both conform).
        # Empty literal (UNKNOWN_ELEMENT) with a single-type-arg protocol trivially
        # conforms -- no elements to check. The pending-list coercion slot needed
        # to finalize the element type is written by the caller AFTER overload
        # resolution picks a winner (see CallAnalyzer._maybe_coerce_empty_list_to_protocol
        # in sema/calls.py); doing it here would cement the first-probed overload's
        # element type even if that overload is later rejected.
        if isinstance(actual, PendingListType):
            if (isinstance(actual.element_type, UnknownElementType)
                    and protocol.type_args and len(protocol.type_args) == 1):
                return ProtocolConformanceKind.EXPLICIT
            return self.classify_protocol_conformance(make_list(actual.element_type), protocol)
        # None equals only None and renders "None"; a recursive alias's
        # self-reference compares and renders as its body does (the
        # in-progress guard answers the cycle).
        if protocol.qualified_name() == qnames.EQUATABLE or protocol.qualified_name() in _TEXT:
            if isinstance(actual, NoneType):
                return ProtocolConformanceKind.EXPLICIT
            if isinstance(actual, AliasRef):
                body = self.ctx.registry.resolve_alias_ref(actual)
                return (self.classify_protocol_conformance(body, protocol)
                        if body is not None else None)

        # A dict / set literal conforms as the container it spells.
        if isinstance(actual, PendingContainerType):
            return self.classify_protocol_conformance(
                actual.spelled(actual.parts()), protocol)

        # An iteration adapter (a generator expression)
        # conforms by the whole contract it offers (`adapter_contract`), its
        # element meeting the step with an owning slot's `Own` peeled -- a
        # protocol with no `Iterable` / `Iterator` ancestor is asked of the
        # contract at the element; an `Iterator[T]` object the contract
        # misses answers by its own members below.
        adapter = isinstance(actual, GenExprType)
        found = (adapter_contract(actual, protocol)
                 if isinstance(protocol, NominalType) else None)
        if found is not None:
            elem, contract, _ = found
            # The contract asks through the cycle guard unless it is the
            # pair already being asked (an `Iterator[T]` object).
            # An owned value-type step (`own_iter(xs)` over `list[int32]`)
            # transfers nothing an element would not: it meets the element.
            if isinstance(elem, OwnType) and elem.wrapped.is_value_type():
                elem = elem.wrapped
            # A compiler adapter's step meets modulo `Own` on both sides
            # (`_adapter_step_fits`); an `Iterator[Own[T]]` object's owned
            # step meets only an owning slot -- else the member walk below
            # refuses it (`_hands_over_lent_step`).
            step_fits = (
                self._adapter_step_fits(elem, contract.type_args[0]) if adapter
                else self.type_ops.types_match_for_inference(
                    elem, unwrap_own(contract.type_args[0])))
            if (step_fits
                    and (self._conformance_by_members(contract, protocol)
                         if contract == actual else
                         self.classify_protocol_conformance(contract, protocol))
                    is not None):
                return ProtocolConformanceKind.EXPLICIT
        if adapter:
            return None

        # CPython's None and int (an int-valued enum member's base) define
        # `__bool__`, so they meet any protocol requiring only it; a plain
        # Enum does not.
        if ((isinstance(actual, NoneType) or is_int_enum_type(actual))
                and (truth_info := protocol_info_of(protocol)) is not None
                and self._requires_only_bool(truth_info)):
            return ProtocolConformanceKind.EXPLICIT

        # Enum/IntEnum: hashable, comparable, and equatable at C++ level, and
        # rendered by the runtime's EnumUtil text.
        if is_enum_type(actual):
            if (protocol.qualified_name() in (qnames.HASHABLE, qnames.COMPARABLE, qnames.EQUATABLE)
                    or protocol.qualified_name() in _TEXT):
                return ProtocolConformanceKind.EXPLICIT

        # Any: satisfies Hashable / Equatable / Stringable / Representable at
        # the type-system level. Runtime ops may panic if the contained T
        # lacks the corresponding capability (see docs/ANY_TYPE_DESIGN.md);
        # this is the trade-off for accepting arbitrary copyable contents.
        # Iterable / Sized / Comparable / Sequence remain non-conforming;
        # the user must narrow first.
        if isinstance(actual, AnyType):
            if protocol.qualified_name() in (
                qnames.HASHABLE,
                qnames.EQUATABLE,
                qnames.STRINGABLE,
                qnames.REPRESENTABLE,
            ):
                return ProtocolConformanceKind.EXPLICIT

        # Composite types conform part-wise (see _PART_WISE). The weakest
        # link shows through: a part that only structurally conforms makes
        # the whole STRUCTURAL, for specificity ranking. A recursive alias
        # re-reaching itself is answered by classify_protocol_conformance's
        # cycle guard.
        part_wise = _part_wise_parts(actual, protocol.qualified_name())
        if part_wise is not None:
            parts, part_qname = part_wise
            part_protocol = (protocol if part_qname == protocol.qualified_name()
                             else _TEXT_PROTOCOLS[part_qname])
            kind = ProtocolConformanceKind.EXPLICIT
            for part in parts:
                part_kind = self.classify_protocol_conformance(part, part_protocol)
                if part_kind is None:
                    return None
                if part_kind is ProtocolConformanceKind.STRUCTURAL:
                    kind = ProtocolConformanceKind.STRUCTURAL
            return kind

        # Bounded type parameter: T: Sized conforms to Sized (and any protocol its bound conforms to)
        if isinstance(actual, TypeParamRef):
            if protocol.qualified_name() in (qnames.STRINGABLE, qnames.REPRESENTABLE):
                return ProtocolConformanceKind.EXPLICIT
            bound = self.type_ops.get_type_param_bound(actual)
            if protocol.qualified_name() == qnames.REFERENCE_TYPE:
                # An object at every instantiation: a reference protocol
                # bound, or a class bound no subclass can make a value type
                # (unlike Copyable / Default below, which a subclass need
                # not keep), reached through a `U: T` chain.
                bound = self.type_ops.chain_bound(actual)
                if bound is None:
                    return None
                if is_protocol_type(bound):
                    return self.classify_protocol_conformance(bound, protocol)
                return (ProtocolConformanceKind.EXPLICIT
                        if returns_cpp_reference_shape(bound) else None)
            if bound is not None and is_protocol_type(bound):
                if (actual == self._readonly_receiver
                        and self._declares_members(protocol)):
                    # Read through a readonly reference, the parameter
                    # meets `protocol` only by bound members a readonly
                    # receiver may run, as a concrete `readonly[C]` does.
                    # A requirement without members asks nothing to be
                    # run, so there is nothing to write through.
                    with self.at_readonly_receiver(bound):
                        return self.classify_protocol_conformance(
                            bound, protocol)
                return self.classify_protocol_conformance(bound, protocol)
            # No protocol-typed bound to delegate to. Stop here rather than
            # fall through: the downstream marker arm runs `not predicate(T)`
            # for markers like Copyable, where the predicate's conservative
            # "no info -> False" returns silently flip to "conforms" through
            # the negation. A type variable without an explicit bound can be
            # instantiated with anything, so we cannot conclude conformance.
            # User-visible consequence: shadow bounds (Box[T].clone[T: Copyable])
            # called from inside an enclosing generic require the enclosing
            # scope to propagate the bound (e.g. class C[T: Copyable] or
            # def m[T: Copyable]).
            return None

        # Every object has CPython's object.__str__ / __repr__: str() falls
        # back to __repr__, and a TPy record with neither renders the default
        # `<module.Class object at 0x...>` its generated `operator<<` writes
        # (`::tpy::__str__` / `repr_of` in runtime/cpp/include/tpy/dunder.hpp
        # implement the chain). A @native or builtin record has that text
        # only through a `__str__` / `__repr__` its C++ answers, or the text
        # protocol its stub declares (a scalar's, which the runtime's
        # `__str__` / `__repr__` overloads render).
        if protocol.qualified_name() in _TEXT and not is_protocol_type(actual):
            record_info = self.ctx.registry.get_record_for_type(actual)
            if record_info is not None and (
                    not (record_info.is_native or record_info.builtin_type_key)
                    or self.ctx.registry.answers_str_or_repr(record_info)
                    or self._check_record_extends(actual, protocol)):
                return ProtocolConformanceKind.EXPLICIT

        return self._conformance_by_members(actual, protocol)

    def leaves_open(self, declared: TpyType | None, t: TpyType) -> bool:
        """Whether a parameter declared `declared` takes a value of type
        `t`, which holds numbers whose type is not decided yet, and says
        nothing about that type: a protocol without type arguments that
        does not name the argument's own type (`Self`) and that the value
        meets whichever types its numbers get."""
        protocol = bare_protocol_param(declared)
        info = protocol_info_of(protocol) if protocol is not None else None
        if info is None or info.is_marker or any(
                contains_self_type(p) for m in self.protocol_method_list(info)
                for p in (*(t for _, t in m.params), m.return_type)):
            return False
        return all(self.type_conforms_to_protocol(form, protocol)
                   for form in number_forms(t))

    def _conformance_by_members(self, actual: TpyType, protocol: NominalType,
                                ) -> ProtocolConformanceKind | None:
        """How `actual` conforms to `protocol` by declaration or member by
        member -- methods with their signatures and fields, inherited ones
        included -- the tail of `classify_protocol_conformance`."""
        # Unified lookup - all protocols (builtin and user) are in the registry
        protocol_info = protocol_info_of(protocol)
        if protocol_info is None:
            return None

        # Protocol-to-protocol: the same protocol, or one inheriting it, at
        # the type arguments its declaration instantiates conforms as
        # declared -- a sub-protocol's declaration is held to each parent's
        # (`subprotocol_conformance_issues`). A bare ancestor asks for its
        # class at any arguments. At arguments differing only in `Own`
        # (`Iterator[Own[Cell]]` at `Iterator[Cell]`) the member walk
        # decides, and a pass is still the declared relation; any other
        # difference refuses, as the arguments' types differ.
        explicit_walk = False
        if is_protocol_type(actual) and isinstance(actual, NominalType):
            at = protocol_ancestor_at(actual, protocol)
            if at is not None:
                if (at.type_args == protocol.type_args
                        or (not protocol.type_args
                            and not same_class(actual, protocol))):
                    # A readonly receiver asks the members themselves, as
                    # for a declared `extends` below.
                    if actual != self._readonly_receiver:
                        return ProtocolConformanceKind.EXPLICIT
                elif ([unwrap_own(a) for a in at.type_args]
                        != [unwrap_own(a) for a in protocol.type_args]):
                    return None
                explicit_walk = True

        # Marker protocols require explicit extends declaration
        if protocol_info.is_marker:
            qname = protocol.qualified_name()
            # ValueType: any type with value semantics conforms implicitly
            if qname == qnames.VALUE_TYPE and actual.is_value_type():
                return ProtocolConformanceKind.EXPLICIT
            # ReferenceType: what a function returns as a C++ reference to
            # the object itself. Authoritative -- a declared `extends` cannot
            # make a value type, a tuple or a union one.
            if qname == qnames.REFERENCE_TYPE:
                return (ProtocolConformanceKind.EXPLICIT
                        if returns_cpp_reference_shape(actual) else None)
            # Copyable: any type whose C++ representation is copy-constructible
            # (i.e. not @nocopy, has no __del__, and -- transitively -- has no
            # @nocopy field or parent). Mirrors what the runtime concept checks.
            # Authoritative -- a user-declared `extends Copyable` on a record
            # whose copy ctor is deleted by codegen (has_del / @nocopy / nested
            # non-copyable) does not grant conformance, because the generated
            # C++ would still reject any Copyable<T>-constrained use.
            if qname == qnames.COPYABLE:
                return (ProtocolConformanceKind.EXPLICIT
                        if not self.ctx.is_type_non_copyable(actual) else None)
            # Default: types that support default construction. Authoritative --
            # a user-declared `extends Default` on a record whose `__init__` has
            # required parameters (or whose default ctor codegen suppresses --
            # see `del_suppresses_default_ctor`) does not grant conformance,
            # because the generated `T{}` would fail to compile. Mirrors the
            # Copyable arm's same-shape fix.
            if qname == qnames.DEFAULT:
                return (ProtocolConformanceKind.EXPLICIT
                        if self._is_default_constructible(actual) else None)
            return (ProtocolConformanceKind.EXPLICIT
                    if self._check_record_extends(actual, protocol) else None)

        # For builtin types, extends_protocols strings are maintained by the compiler
        # and are always consistent with the actual C++ implementation. Treat as
        # authoritative to avoid re-checking methods we know exist.
        # A readonly receiver asks the members themselves: a declared
        # `extends` does not say which of them it may run.
        if (actual != self._readonly_receiver
                and self._check_builtin_extends(actual, protocol)):
            return ProtocolConformanceKind.EXPLICIT

        requirements = self._method_requirements(actual, protocol,
                                                 protocol_info)
        if requirements is None:
            return None
        for req in requirements:
            if not self.type_has_method_with_signature(actual, req):
                return None
        type_subst = self._requirement_subst(actual, protocol, protocol_info)

        # Collect all required fields (including inherited)
        all_fields = self.collect_protocol_fields(protocol_info)
        for field_name, field_type in all_fields:
            expected_type = self.type_ops.substitute_types(field_type, type_subst)
            if not self.type_has_field_with_type(actual, field_name, expected_type):
                return None

        return (ProtocolConformanceKind.EXPLICIT if explicit_walk
                else ProtocolConformanceKind.STRUCTURAL)

    def _check_record_extends(self, actual: TpyType, protocol: NominalType) -> bool:
        """Check if a type extends a protocol via record-level declarations.

        Unified check for both user records (implemented_protocols) and
        builtin types (extends_protocols strings). Used for marker protocols
        where explicit declaration is the only conformance path.
        """
        record_info = self.ctx.registry.get_record_for_type(actual)
        if record_info is None:
            return False

        # User records: check implemented_protocols (concrete NominalTypes)
        # Build substitution map for generic records (e.g., ArrayList[T, N] instantiated as ArrayList[int32, 8])
        type_subst: dict[str, TpyType] = {}
        if record_info.type_params and isinstance(actual, NominalType) and actual.type_args:
            for param_name, arg in zip(record_info.type_params, actual.type_args):
                if isinstance(arg, TpyType):  # skip int-kind params (e.g. N: int)
                    type_subst[param_name] = arg

        target_qname = protocol.qualified_name() or get_protocol_qname(protocol.name)
        for impl_proto in record_info.implemented_protocols:
            if impl_proto_matches_name(impl_proto, protocol.name, target_qname):
                if len(protocol.type_args) == 0:
                    return True
                # Substitute type params in impl_proto's type_args before comparing
                resolved_args = tuple(
                    self.type_ops.substitute_types(a, type_subst) if type_subst else a
                    for a in impl_proto.type_args
                )
                if resolved_args == protocol.type_args:
                    return True

        # Builtin types: check extends_protocols strings
        return self._match_extends_protocols(record_info, actual, protocol)

    def _check_builtin_extends(self, actual: TpyType, protocol: NominalType) -> bool:
        """Check extends_protocols for builtin types only (non-marker protocols)."""
        record_info = self.ctx.registry.get_record_for_type(actual)
        if record_info is None or not record_info.extends_protocols:
            return False
        return self._match_extends_protocols(record_info, actual, protocol)

    def _match_extends_protocols(
        self, record_info: RecordInfo, actual: TpyType, protocol: NominalType,
    ) -> bool:
        """Match extends_protocols strings against an expected protocol."""
        if not record_info.extends_protocols:
            return False
        type_params = builtin_modules.extract_type_params(actual)
        for ext in record_info.extends_protocols:
            match = re.match(r"(\w+)\[(.+)\]$", ext)
            if match:
                ext_protocol = match.group(1)
                ext_type_str = match.group(2)
                if ext_protocol == protocol.name and len(protocol.type_args) == 1:
                    actual_type_arg = builtin_modules._resolve_extends_type_arg(ext_type_str, type_params)
                    if actual_type_arg is None:
                        continue
                    if actual_type_arg == protocol.type_args[0]:
                        return True
                    # Widening-only at the element level: list[int16] satisfies
                    # Iterable[int32], list[int32] satisfies Iterable[BigInt],
                    # but list[int32] does NOT satisfy Iterable[uint8].
                    if is_protocol_type_arg_widening(
                        actual_type_arg, protocol.type_args[0], self.ctx.default_int_type,
                    ):
                        return True
            elif ext == protocol.name and not protocol.type_args:
                return True
        return False

    def _is_default_constructible(self, actual: TpyType) -> bool:
        """Whether TPy can build a fully initialized value from `T()` with no
        arguments -- the rule of the `Default` marker, of an aggregate's
        `Record()` and of the constructor split-point check. For an aggregate
        that is stricter than CPython, whose `T()` leaves a field without a
        default unset. Not C++
        default construction: codegen gives a record with a required-argument
        `__init__` `X() = default;` too (`typesys.cpp_default_init`), which a
        Python-level `T()` must not reach."""
        # All primitive value types are default-constructible
        if (is_numeric_type(actual) or is_char_type(actual)
                or is_str_category(actual)):
            return True
        # Empty containers are default-constructible
        if is_list(actual) or is_span(actual) or is_dict(actual) or is_set(actual):
            return True
        # Optional[T] is default-constructible (std::nullopt)
        if isinstance(actual, OptionalType):
            return True
        # Ptr[T] is a raw pointer (T*); default-constructible to nullptr.
        if isinstance(actual, PtrType):
            return True
        # Array[T, N] is default-constructible if element T is
        if is_array(actual):
            elem = actual.get_element_type()
            if elem is not None:
                default_proto = NominalType("Default", (), is_protocol=True)
                return self.type_conforms_to_protocol(elem, default_proto)
            return False
        # Tuple types: default-constructible if all element types are
        if isinstance(actual, TupleType):
            default_proto = NominalType("Default", (), is_protocol=True)
            return all(
                self.type_conforms_to_protocol(et, default_proto)
                for et in actual.element_types
            )
        # User records: default-constructible if __init__ has no required params.
        # Tolerate unresolved parser placeholders (make_default[Point]() type_args
        # may not have flowed through resolve_type) by looking up the registry
        # directly and filtering out @builtin_type stubs.
        if isinstance(actual, NominalType) and not actual.is_protocol:
            # Type-aware lookup: qname-first so cross-module parents (e.g. an
            # imported `Child(Parent)` whose parent lives in another file)
            # resolve correctly, with short-name fallback already built-in.
            record = self.ctx.registry.get_record_for_type(actual)
            if record is None or record.builtin_type_key:
                return False
            # Records whose default ctor codegen suppresses must not be reported
            # as default-constructible here either, or sema accepts a call that
            # the C++ build will silently delete. The shared predicate captures
            # all three cases: @nocopy + __del__ (Box, Rc), __del__ + required-
            # param __init__, __del__ + no __init__ + indeterminate-init field.
            if del_suppresses_default_ctor(record):
                return False
            if not record.has_init:
                # Aggregate records have an implicit field-wise C++ ctor;
                # default-constructible iff every field type and parent is,
                # as the receiver's arguments instantiate it.
                subst = self.type_ops.build_type_substitution(actual)
                for p in record.parents:
                    if not self._is_default_constructible(
                            self.type_ops.substitute_type_params(p, subst)
                            if subst else p):
                        return False
                for fld in record.fields:
                    # An in-class initializer makes the field
                    # default-constructible regardless of its type's ctor.
                    if fld.default_expr is not None:
                        continue
                    if not self._is_default_constructible(
                            self.type_ops.field_type_at(fld.type, subst)):
                        return False
                return True
            required = sum(1 for _, _, default in record.init_params if default is None)
            return required == 0
        # TypeParamRef: only if it has an explicit Default bound (checked via
        # the standard bound-propagation path in type_conforms_to_protocol)
        return False

    # Protocols that ListRepeatType conforms to (lazy repeat range)
    _LIST_REPEAT_PROTOCOLS = {"Iterable", "Sized", "NativeIterable", "NativeRangeConstructible"}
    _GENEXPR_PROTOCOLS = {"Iterable", "Iterator"}

    def type_extends_any_protocol(self, actual: TpyType, protocol_name: str) -> bool:
        """Check if a type extends any variant of a protocol (ignoring type args).

        Unified check for both user records and builtin types.
        Replaces builtin_modules.type_extends_any().
        """
        # ListRepeatType conforms to iteration/sizing protocols
        if isinstance(actual, ListRepeatType):
            return protocol_name in self._LIST_REPEAT_PROTOCOLS
        if isinstance(actual, GenExprType):
            return protocol_name in self._GENEXPR_PROTOCOLS

        record_info = self.ctx.registry.get_record_for_type(actual)
        if record_info is None:
            return False

        # User records: check implemented_protocols
        target_qname = get_protocol_qname(protocol_name)
        for impl_proto in record_info.implemented_protocols:
            if impl_proto_matches_name(impl_proto, protocol_name, target_qname):
                return True

        # Extends strings are unqualified (only set on builtin types)
        for ext in record_info.extends_protocols:
            match = re.match(r"(\w+)(?:\[.+\])?$", ext)
            if match and match.group(1) == protocol_name:
                return True

        return False

    def type_has_method_with_signature(
        self, actual: TpyType, req: '_MethodRequirement', *,
        bind_self: bool = True,
    ) -> bool:
        """Whether `actual` has a member meeting requirement `req`
        (`_member_meets`): a record's or builtin's overloads, or a
        protocol's effective member (`protocol_method_list`) at `actual`'s
        type arguments, its `Self` bound to `actual` unless `bind_self` is
        False (a sub-protocol's declaration check, where `Self` is met only
        by `Self`)."""
        if is_protocol_type(actual):
            member = self._protocol_member_at(actual, req.name, bind_self)
            # Through a readonly receiver only a readonly member runs, as
            # for a record's (`_matching_overloads`).
            return (member is not None
                    and (member[2] or not self._asks_readonly_receiver(actual))
                    and self._member_meets(actual, *member, req,
                                           params_whole=member[2]))
        return bool(self._matching_overloads(actual, req))

    def _protocol_member_at(
        self, actual: NominalType, name: str, bind_self: bool,
    ) -> tuple[list[ParamInfo], TpyType, bool] | None:
        """Protocol `actual`'s effective member `name` as `_member_meets`
        reads it -- parameters, return type, readonly -- substituted at
        `actual`, or None."""
        protocol_info = protocol_info_of(actual)
        if protocol_info is None:
            return None
        type_subst: dict[str, TpyType] = {"Self": actual} if bind_self else {}
        type_subst.update(type_param_subst(actual, protocol_info))

        def subst(t: TpyType) -> TpyType:
            return self.type_ops.substitute_types(t, type_subst) if type_subst else t
        for sig in self.protocol_method_list(protocol_info):
            if sig.name == name:
                return (sig.param_infos(subst), subst(sig.return_type),
                        requirement_whole_readonly(sig, protocol_info))
        return None

    def _member_meets(self, actual: TpyType, params: list[ParamInfo],
                      return_type: TpyType, readonly: bool,
                      req: '_MethodRequirement', *, params_whole: bool) -> bool:
        """The one member relation of structural conformance: a member of
        `actual` meets a requirement when it is readonly where it must be
        (a call through a readonly receiver runs only a readonly member,
        whatever its return converts to), its return matches
        (`_protocol_type_matches`, `Own[...]` around a returned value type
        asking nothing), it takes every call the requirement admits
        (`_call_shape_mismatch`; `params_whole`: the member is
        whole-readonly, its parameters readonly by declaration), and -- for
        an iteration member -- no overload of it hands over a step leaf the
        requirement lends (`_hands_over_lent_step`)."""
        if req.readonly and not readonly:
            return False
        if not self._protocol_type_matches(
                return_type, _return_modulo_own(req.return_type)):
            return False
        if self._call_shape_mismatch(params, req.params, params_whole,
                                     req.readonly) is not None:
            return False
        return not self._hands_over_lent_step(actual, req)

    def _call_shape_mismatch(
        self, member: list[ParamInfo], required: list[ParamInfo],
        member_whole: bool, required_whole: bool,
    ) -> tuple[str, ParamInfo] | None:
        """The first reason `member` does not take every call `required`
        admits, with the parameter it is about, or None. A call through a
        protocol passes its arguments in the requirement's order, by
        position, so the two lists are matched position by position: a
        positional requirement takes a member parameter still passable
        positionally, a keyword-only one the same name, a default stays a
        default, each type takes the required one (`_param_meets`), and
        every member parameter past the requirement's is optional. A
        member with `*args` or `**kwargs` meets none: the call through the
        protocol does not pack arguments into them.

        Reasons: "variadic", "missing", "keyword_only", "renamed",
        "default", "type", "extra"."""
        packed = next((p for p in member if p.is_variadic or p.is_kwargs), None)
        if packed is not None:
            return "variadic", packed
        for i, rp in enumerate(required):
            if i >= len(member):
                return "missing", rp
            mp = member[i]
            if rp.keyword_only:
                if mp.name != rp.name or mp.positional_only:
                    return "renamed", mp
            elif mp.keyword_only:
                return "keyword_only", mp
            if rp.has_default and not mp.has_default:
                return "default", mp
            if not self._param_meets(declared_param(mp.type, member_whole),
                                     declared_param(rp.type, required_whole)):
                return "type", mp
        for mp in member[len(required):]:
            if not mp.has_default:
                return "extra", mp
        return None

    def _param_meets(self, member: DeclaredParam, required: DeclaredParam) -> bool:
        """A member parameter takes every argument the required one does,
        both as declared (`DeclaredParam`): its access takes the required
        one's (`declared_param_takes`), and the member's core takes the
        required core (`_protocol_type_matches`),
        or the required core is a type parameter whose bound the member's
        core takes (`f(x: HasN)` for `f(x: T)` with `T: HasN`)."""
        if not declared_param_takes(member, required):
            return False
        if self._protocol_type_matches(member.core, required.core):
            return True
        bound = (required.core.bound
                 if isinstance(required.core, TypeParamRef) else None)
        # Every T is a bound value, so the bound must fit the member's
        # parameter, not the other way round: `f(x: A)` for one conformer
        # `A` would refuse the other conformers T may be.
        return bound is not None and self._protocol_type_matches(bound, member.core)

    def _requirement_subst(self, actual: TpyType, protocol: NominalType,
                           protocol_info: 'ProtocolInfo',
                           bind_self: bool = True,
                           ) -> dict[str, TpyType] | None:
        """`Self` (unless `bind_self` is False) and the protocol's type
        parameters at `actual`; None when the protocol's type arguments do
        not fit its parameters."""
        type_subst: dict[str, TpyType] = {"Self": actual} if bind_self else {}
        if protocol_info.type_params and protocol.type_args:
            if len(protocol_info.type_params) != len(protocol.type_args):
                return None
            type_subst.update(zip(protocol_info.type_params,
                                  protocol.type_args))
        return type_subst

    def _method_requirements(self, actual: TpyType, protocol: NominalType,
                             protocol_info: 'ProtocolInfo',
                             bind_self: bool = True,
                             ) -> 'list[_MethodRequirement] | None':
        """Every method `protocol` requires of `actual` (inherited ones
        included), substituted at it -- the structural conformance walk's
        list, read by the conformance check, its diagnostic and
        `protocol_members_on`."""
        type_subst = self._requirement_subst(actual, protocol, protocol_info,
                                             bind_self)
        if type_subst is None:
            return None
        def subst(t: TpyType) -> TpyType:
            return self.type_ops.substitute_types(t, type_subst)
        return [_MethodRequirement(
            sig.name, sig.param_infos(subst), subst(sig.return_type),
            requirement_whole_readonly(sig, protocol_info))
            for sig in self.collect_protocol_methods(protocol_info)]

    def protocol_members_on(self, actual: TpyType, protocol: NominalType,
                            ) -> list[FunctionInfo] | None:
        """The methods of `actual` a call through structural protocol
        `protocol` may run on it, as roots: for every method the
        conformance walk requires (`_method_requirements`), EVERY
        non-consuming same-name overload (`_member_overloads`), and --
        where an `__iter__` hands back the object itself -- its
        `__next__`, which the iteration runs too. Every overload counts
        because C++ re-resolves the plain-name call inside the protocol's
        template by receiver and arguments, so no pick made here is the
        one it makes: the caller stays const only when every overload is
        const, and then C++ picks the same one either way. None where one
        does not resolve: `actual` is no record (a protocol, a type
        parameter), a builtin conforms by declaration alone, the protocol's
        type arguments do not fit. A protocol of fields only answers no
        member -- unless it or an ancestor is a marker or a C++ concept,
        whose rule may run the type's dunders."""
        protocol_info = protocol_info_of(protocol)
        if (protocol_info is None or is_protocol_type(actual)
                or isinstance(actual, (TypeParamRef, AnyType))):
            return None
        requirements = self._method_requirements(actual, protocol,
                                                 protocol_info)
        if requirements is None:
            return None
        if not requirements:
            return [] if self._fields_only(protocol_info) else None
        members: list[FunctionInfo] = []
        for req in requirements:
            overloads = self._member_overloads(actual, req.name)
            if not overloads:
                return None
            members += [m.root for m in overloads]
            if req.name == "__iter__" and any(
                    self.returns_self(actual, m.return_type)
                    for m in overloads):
                nexts = self._member_overloads(actual, "__next__")
                if not nexts:
                    return None
                members += [m.root for m in nexts]
        return members

    @staticmethod
    def _fields_only(protocol_info: 'ProtocolInfo') -> bool:
        """Whether no protocol along `protocol_info`'s ancestry is a marker
        or a C++ concept: its methods are then all the conformance runs."""
        pending, seen = [protocol_info], set()
        while pending:
            info = pending.pop()
            if info.qualified_name() in seen:
                continue
            seen.add(info.qualified_name())
            if info.is_marker or info.cpp_concept is not None:
                return False
            for parent in info.parent_protocols:
                parent_info = protocol_info_of(parent)
                if parent_info is None:
                    return False
                pending.append(parent_info)
        return True

    def _member_overloads(self, actual: TpyType,
                          method_name: str) -> list[FunctionInfo]:
        """Every overload of `actual`'s method `method_name` a borrowed
        receiver may run: all but the consuming ones."""
        return [resolved for _method, resolved in
                self._substituted_overloads(actual, method_name)
                if not resolved.is_consuming]

    def declared_steps(self, t: TpyType) -> list[TpyType] | None:
        """THE step fact: what one step of iterating a value of type `t`
        may produce, as declared -- `Own` markers kept -- one entry per
        member C++ may select: each non-consuming `__iter__` overload
        callable with no argument, its declared return as the declaring
        class spells it (a substituted `Own` type argument hands nothing
        over: `Bag[Own[Cell]]` over `__next__ -> T` lends) or at a protocol
        value's type arguments; where it hands back the object itself
        (`returns_self`), the effective `__next__` overloads, else the
        returned iterator's steps at the type arguments that return writes,
        their `Own` peeled (`__iter__ -> SpanIter[Pt]` steps `Pt`,
        `SpanIter[Own[Cell]]` a lent `Cell`). A type with
        no such member answers through
        `get_iterable_element_type(keep_own=True)`. None when nothing
        declares it -- a type parameter's included (a loop over its value
        reads its bound, `step_handover_paths`) -- and when the
        type's only `__iter__` consumes (`consuming_only`): whether a step
        hands over is then the object's hand-over verdict, which the caller
        asks (`owning_arg`)."""
        return self._declared_steps(t, frozenset(), False)

    def _declared_steps(self, t: TpyType, active: frozenset[TpyType],
                        written: bool) -> list[TpyType] | None:
        """`declared_steps`; `written` reads a record's members at the type
        arguments `t` spells -- a returned iterator, whose arguments its
        declaration writes -- rather than as their declaring class does,
        each argument's `Own` peeled (`_own_peeled_args`)."""
        bare = peel_slot(t)
        if written:
            bare = _own_peeled_args(bare)
        # `active` holds the types on the current path only, so sibling
        # overloads returning the same iterator each read it.
        if isinstance(bare, TypeParamRef) or bare in active:
            return None
        active = active | {bare}
        iters = self._iteration_members(bare, "__iter__", written)
        if not iters and consuming_only(bare, self.ctx.registry):
            # Its only `__iter__` consumes it: no step runs on a borrowed
            # receiver, and whether one hands over is the hand-over
            # verdict of the object (`owning_arg`), not a declaration.
            return None
        if not iters:
            nexts = self._iteration_members(bare, "__next__", written)
            if nexts:
                return nexts
            elem = builtin_modules.get_iterable_element_type(
                bare, registry=self.ctx.registry, keep_own=True)
            return [elem] if elem is not None else None
        steps: list[TpyType] = []
        for ret in iters:
            found = self.iter_return_steps(bare, ret, active, written)
            if found is None:
                return None
            steps += found
        return steps

    def _iteration_members(self, t: TpyType, name: str,
                           written: bool = False) -> list[TpyType]:
        """The declared returns of `t`'s non-consuming `name` overloads
        callable with no argument (every parameter defaulted): a record's
        as its declaring class spells them -- or, `written`, at `t`'s type
        arguments (`_substituted_overloads`) -- a protocol's effective
        member (`protocol_method_list`) at the protocol value's type
        arguments."""
        if is_protocol_type(t) and isinstance(t, NominalType):
            info = protocol_info_of(t)
            if info is None:
                return []
            subst = self._requirement_subst(t, t, info)
            return [self.type_ops.substitute_types(sig.return_type, subst)
                    if subst else sig.return_type
                    for sig in self.protocol_method_list(info)
                    if sig.name == name
                    and all(p.has_default for p in sig.param_infos())]
        # The `Ref` a borrow return carries is its C++ form, not the step.
        # A class TPy emits steps as its instantiation substitutes them
        # (`Box[Own[P]]` over `-> Iterator[T]` hands over, as its twin).
        at_args = written or own_arg_is_identity(type_def_of(t))
        return [unwrap_ref_type(resolved.return_type if at_args
                                else method.return_type)
                for method, resolved in self._substituted_overloads(t, name)
                if runs_as_step_member(resolved)]

    def iter_return_steps(self, actual: TpyType, ret: TpyType,
                          active: frozenset[TpyType] = frozenset(),
                          written: bool = False) -> list[TpyType] | None:
        """The steps an `__iter__` of `actual` declared `-> ret` produces --
        its entries of `declared_steps`: those of `actual`'s effective
        `__next__` (an override included) where it hands back the object
        itself, else the returned iterator's, read at the type arguments
        `ret` writes."""
        if self.returns_self(actual, ret):
            return self._iteration_members(actual, "__next__", written) or None
        return self._declared_steps(ret, active, True)

    def returns_self(self, actual: TpyType, ret: TpyType) -> bool:
        """An `__iter__` of `actual` declared `-> ret` hands back the object
        itself: `Self`, `actual`'s class, or -- what an inherited
        `def __iter__(self) -> "Base": return self` spells -- one of its
        ancestor classes."""
        bare = peel_slot(ret)
        if isinstance(bare, SelfType):
            return True
        if not isinstance(bare, NominalType) or not isinstance(actual, NominalType):
            return False
        if same_class(actual, bare):
            return True
        if bare.is_protocol or actual.is_protocol:
            return False
        rec = self.ctx.registry.get_record_for_type(actual)
        return (rec is not None
                and self.ctx.registry.ancestor_entry(rec, bare) is not None)

    def _iteration_requirements(self, actual: TpyType, protocol: NominalType,
                                info: 'ProtocolInfo',
                                ) -> 'list[_MethodRequirement]':
        """`protocol`'s required iteration members at `actual`: its
        argument-less `__iter__` and its `__next__`."""
        return [req for req in self._method_requirements(actual, protocol, info) or ()
                if req.name == "__next__"
                or (req.name == "__iter__"
                    and all(p.has_default for p in req.params))]

    def _required_step(self, actual: TpyType,
                       req: '_MethodRequirement') -> list[TpyType] | None:
        """The steps an iteration requirement `req` asks of `actual`: an
        argument-less `__next__`'s return, the `declared_steps` of the
        iterator an argument-less `__iter__` returns; None for any other
        member and for an `__iter__` handing back `actual` itself, whose
        `__next__` requirement asks for the step."""
        if (req.name not in ("__iter__", "__next__")
                or not all(p.has_default for p in req.params)):
            return None
        if req.name == "__next__":
            return [req.return_type]
        if self.returns_self(actual, req.return_type):
            return None
        return self.declared_steps(peel_slot(req.return_type))

    def _hands_over_lent_step(self, actual: TpyType,
                              req: '_MethodRequirement') -> bool:
        """`actual`'s member `req.name` hands over a step leaf the
        iteration requirement `req` lends: an owning iterator fits only an
        owning slot, whose callee keeps nothing of a step past it. Every
        overload C++ may select counts (`_iteration_members`), each as its
        declaring class spells it, so one handing over fails the member
        whichever one meets the rest of `req`."""
        required = self._required_step(actual, req)
        if not required:
            return False
        if req.name == "__next__":
            steps: list[TpyType] = self._iteration_members(actual, "__next__")
        else:
            steps = []
            for ret in self._iteration_members(actual, "__iter__"):
                steps += self.iter_return_steps(actual, ret) or ()
        return any(step_hands_over_lent(r, s, _conformance_reference_paths)
                   for r in required for s in steps)

    def steps_handed_over(self, source: TpyExpr | None) -> bool:
        """`source` hands every reference leaf of its step over
        (`step_handover_paths`, the one rule a loop over it reads), so its
        steps move into an owning slot. Both read `source`'s own type."""
        # binding_ownership reaches this module through iter_loans.
        from .binding_ownership import step_handover_paths
        if source is None:
            return False
        t = self.ctx.get_expr_type(source)
        steps = self.declared_steps(t) if t is not None else None
        if not steps:
            return False
        step = unwrap_ref_type(steps[0])
        paths = step_handover_paths(self.ctx, source, step)
        # A value leaf is copied whoever owns it: only references count.
        return all(any(r[:len(p)] == p for p in paths)
                   for r in _conformance_reference_paths(step, ()))

    def _adapter_step_fits(self, elem: TpyType, required: TpyType) -> bool:
        """A generator expression yielding `elem` meets a step requirement
        `required`: the element matches modulo the slot's `Own`."""
        return self.type_ops.types_match_for_inference(unwrap_own(elem),
                                                       unwrap_own(required))

    def step_handover_hint(self, actual: TpyType, protocol: TpyType,
                           at_param: bool, spell: Callable[[TpyType], str],
                           *, declare: bool = True) -> str | None:
        """The remedy for a value of type `actual` refused at a lending
        protocol `protocol` because its steps are handed over: an owning
        element slot, or collecting the steps first -- at a protocol with
        members beyond iteration, which an element slot would drop, the
        lending iteration it declares. A type parameter answers by its
        bound. None when the refusal has another cause. `declare` False
        leaves out redeclaring the parameter (an overload set's).

        A value refused only because a plain method fills a `@readonly`
        requirement is told which method to declare -- worded only where
        the refusal is the committed one (`slot_step_commits`): a query or
        probe step discards its message, and the wording re-asks
        conformance per member."""
        if not (isinstance(protocol, NominalType) and is_protocol_type(protocol)):
            return None
        plain = (self.readonly_fill_hint(actual, protocol, spell(actual),
                                         spell(protocol))
                 if isinstance(actual, NominalType)
                 and self.ctx.slot_step_commits() else None)
        if plain is not None:
            return plain
        source = actual
        if isinstance(source, TypeParamRef):
            bound = self.type_ops.get_type_param_bound(source)
            if bound is None:
                return None
            source = bound
        required = self.declared_steps(protocol)
        steps = self.declared_steps(source)
        if (not required or len(required) != 1 or not steps
                or not any(step_hands_over_lent(required[0], s,
                                                _conformance_reference_paths)
                           for s in steps)):
            return None
        info = protocol_info_of(protocol)
        if info is None:
            return None
        iteration = self._iteration_requirements(protocol, protocol, info)
        if (self.collect_protocol_fields(info)
                or len(iteration) != len(self._method_requirements(
                    protocol, protocol, info) or ())):
            # An owning element slot would drop the protocol's other
            # members: name its own lending iteration instead.
            if not iteration:
                return None
            return (f"'{spell(actual)}' hands over its steps, where "
                    f"'{spell(protocol)}' lends them (its '{iteration[0].name}' "
                    f"returns '{spell(iteration[0].return_type)}')")
        if (protocol.qualified_name() in (qnames.ITERABLE, qnames.ITERATOR)
                and len(protocol.type_args) == 1):
            owning = dataclasses.replace(protocol,
                                         type_args=(OwnType(required[0]),))
        else:
            owning = NominalType("Iterable", (OwnType(required[0]),), True,
                                 qnames.ITERABLE)
        if not self.type_conforms_to_protocol(source, owning):
            return None
        if not declare:
            return (f"'{spell(actual)}' hands over its steps; collect them "
                    f"first (list(...))")
        target = "the parameter" if at_param else "it"
        return (f"'{spell(actual)}' hands over its steps; declare "
                f"{target} '{spell(owning)}' to take them, or "
                f"collect them first (list(...))")

    def _matching_overloads(self, actual: TpyType,
                            req: '_MethodRequirement') -> list[FunctionInfo]:
        """The overloads of record or builtin `actual`'s method `req.name`
        (inherited ones included, substituted at `actual`) meeting `req`
        (`_member_meets`) -- the structural conformance check's member
        match. A diagnostic's question (`_ignoring_undeclared_readonly`)
        reaches the conformance a member's signature asks in turn as well."""
        ignoring = self._ignoring_undeclared
        readonly_receiver = self._asks_readonly_receiver(actual)
        return [resolved for _method, resolved
                in self._substituted_overloads(actual, req.name)
                if (not readonly_receiver
                    or readonly_receiver_may_run(resolved))
                and self._member_meets(
                    actual, resolved.params, resolved.return_type,
                    ignoring or _meets_readonly(resolved), req,
                    params_whole=ignoring or resolved.declares_whole_readonly)]

    def has_required_member_names(self, actual: TpyType,
                                  protocol: NominalType) -> bool:
        """Whether record or builtin `actual` has a method or field of every
        name `protocol` requires -- what its conformance needs at any
        binding of the protocol's type parameters. A marker or C++-concept
        protocol decides by a rule of its own, which any type may meet."""
        info = protocol_info_of(protocol)
        record = self.ctx.registry.get_record_for_type(actual)
        if (info is None or record is None or info.is_marker
                or info.cpp_concept is not None):
            return True
        requirements = self._method_requirements(actual, protocol, info)
        if requirements is None:
            return True
        return (all(self._substituted_overloads(actual, req.name)
                    for req in requirements)
                and all(self._record_field_type(actual, record, name)
                        is not None
                        for name, _ in self.collect_protocol_fields(info)))

    def _declares_members(self, protocol: NominalType) -> bool:
        """Whether `protocol` requires any method or field, its parents'
        included."""
        info = protocol_info_of(protocol)
        return bool(self.collect_protocol_methods(info)
                    or self.collect_protocol_fields(info))

    def _asks_readonly_receiver(self, actual: TpyType) -> bool:
        """Whether `actual`'s members are asked through a readonly receiver
        -- only members a readonly receiver may run meet a requirement --
        unless a diagnostic's question counts undeclared ones
        (`_ignoring_undeclared_readonly`)."""
        return (actual == self._readonly_receiver
                and not self._ignoring_undeclared)

    @contextlib.contextmanager
    def _ignoring_undeclared_readonly(self) -> Iterator[None]:
        """Conformance that counts a member filling a `@readonly`
        requirement by signature, though not declared readonly. Asked only
        to word a refusal -- which members fill a requirement by signature
        alone (`plain_readonly_fill`) -- never by selection or acceptance,
        which read the declaration (`tpyc/test_readonly_readers.py` holds
        the callers)."""
        saved = self._ignoring_undeclared
        self._ignoring_undeclared = True
        try:
            yield
        finally:
            self._ignoring_undeclared = saved

    def readonly_bound_hint(self, type_arg: TpyType, bound: TpyType, *,
                            remedy: bool = True) -> str:
        """': <why>' when `type_arg` misses protocol `bound` only because
        plain members fill `@readonly` requirements (`readonly_fill_hint`),
        else ""."""
        receiver = readonly_receiver_of(leaves_as_numbers(unwrap_own(type_arg)))
        actual = unwrap_readonly(leaves_as_numbers(unwrap_own(type_arg)))
        bound = unwrap_own(bound)
        if not (isinstance(actual, NominalType) and isinstance(bound, NominalType)
                and is_protocol_type(bound)):
            return ""
        with (self.at_readonly_receiver(receiver) if receiver is not None
              else contextlib.nullcontext()):
            plain = self.readonly_fill_hint(
                actual, bound, user_type_name(actual), user_type_name(bound),
                remedy=remedy)
        return "" if plain is None else ": " + plain

    def readonly_fill_facts(
            self, views: 'list[FunctionInfo]', args: 'CallSource',
            subst: 'Mapping[str, TpyType] | None' = None) -> list[str]:
        """What a refusal of an overloaded call none of `views` takes
        states: for each variant, each argument filling a `@readonly`
        requirement of the protocol its parameter asks for
        (`protocol_slots`, at `subst`) with a plain member, and each type
        argument of `subst` meeting the variant's bound only so -- the
        facts alone, since another argument may refuse the variant too."""
        facts: list[str] = []
        for f in views:
            bound = bind(args, f.params, f.name)
            if isinstance(bound, BindReject):
                continue
            for at in args.addresses:
                i = bound.param_at(at)
                t = args.at(at)
                if i is None or t is None:
                    continue
                actual = unwrap_readonly(unwrap_own(unwrap_ref_type(t)))
                if not isinstance(actual, NominalType):
                    continue
                for slot in self.protocol_slots(f, f.params[i].type, subst):
                    h = self.readonly_fill_hint(actual, slot, actual.name,
                                                user_type_name(slot),
                                                remedy=False)
                    if h is not None:
                        facts.append(h)
            for name, arg in (subst or {}).items():
                tp_bound = (f.type_param_bounds or {}).get(name)
                if tp_bound is None or self.satisfies_bound(arg, tp_bound, subst):
                    continue
                h = self.readonly_bound_hint(
                    arg, self.substituted_bound(tp_bound, subst), remedy=False)
                if h:
                    facts.append(h[2:])
        return list(dict.fromkeys(facts))

    def protocol_slots(self, f: FunctionInfo, ptype: TpyType,
                       subst: 'Mapping[str, TpyType] | None' = None,
                       ) -> list[NominalType]:
        """The protocols parameter type `ptype` of `f` asks an argument to
        conform to, at `subst`: itself, an optional's or a union's protocol
        members, or a type parameter's protocol bound, owned or not."""
        bare = unwrap_own(unwrap_readonly(unwrap_ref_type(ptype)))
        if isinstance(bare, OptionalType):
            bare = bare.inner
        parts = bare.members if isinstance(bare, UnionType) else (bare,)
        found: list[NominalType] = []
        for part in parts:
            part = unwrap_own(unwrap_readonly(unwrap_ref_type(part)))
            if isinstance(part, TypeParamRef):
                bound = (f.type_param_bounds or {}).get(part.name)
                part = (self.substituted_bound(bound, subst)
                        if bound is not None else None)
            elif subst:
                part = self.type_ops.substitute_type_params(part, dict(subst))
            if isinstance(part, NominalType) and part.is_protocol:
                found.append(part)
        return found

    def readonly_fill_hint(self, actual: TpyType, protocol: NominalType,
                           owner: str, shown: str, *,
                           remedy: bool = True) -> str | None:
        """Why `actual` misses `protocol` when plain members filling
        `@readonly` requirements by signature but not by declaration are
        all that stands between them (`plain_readonly_fill`): each member,
        and with `remedy` the declaration to edit
        (`readonly_requirement_hint`). `owner` and `shown` spell `actual`
        and `protocol`; a fill nested in a member's signature or a bound
        names its own owner and protocol."""
        fills = self.plain_readonly_fill(actual, protocol)
        if not fills:
            return None
        return "; ".join(dict.fromkeys(
            readonly_requirement_hint(
                owner if at is actual else user_type_name(at), member,
                shown if required is protocol else user_type_name(required),
                defined_in_library(self.ctx, member), remedy=remedy,
                receiver=at == self._readonly_receiver)
            for at, member, required in fills))

    def plain_readonly_fill(
            self, actual: TpyType, protocol: NominalType,
            seen: 'set[tuple[TpyType, NominalType]] | None' = None,
    ) -> 'list[tuple[TpyType, FunctionInfo, NominalType]]':
        """Every `(owner, member, protocol')`: a plain `member` of `owner`
        filling the `@readonly` requirement of its name in `protocol'` by
        signature but not by declaration, when `actual` conforms to
        `protocol` only ignoring that (`_ignoring_undeclared_readonly`) --
        at `protocol` itself, or nested in the conformance a member's
        return, parameters or class-shadowed bounds ask in turn. Empty when
        `actual` conforms by declaration, or not even ignoring it."""
        info = protocol_info_of(protocol)
        seen = set() if seen is None else seen
        if (info is None or (actual, protocol) in seen
                or self.type_conforms_to_protocol(actual, protocol)):
            return []
        with self._ignoring_undeclared_readonly():
            if not self.type_conforms_to_protocol(actual, protocol):
                return []
        seen.add((actual, protocol))
        fills: list[tuple[TpyType, FunctionInfo, NominalType]] = []
        for req in self._method_requirements(actual, protocol, info) or ():
            if self._matching_overloads(actual, req):
                continue
            with self._ignoring_undeclared_readonly():
                ignoring = self._matching_overloads(actual, req)
            plain = [r for r in ignoring if not _meets_readonly(r)]
            if req.readonly and plain:
                fills += [(actual, r, protocol) for r in plain]
                continue
            if actual == self._readonly_receiver:
                # Read through a readonly reference: a member its receiver
                # may not run, as the concrete call's refusal names it.
                held = [r for r in ignoring
                        if not readonly_receiver_may_run(r)]
                if held:
                    fills += [(actual, r, protocol) for r in held]
                    continue
            for r in ignoring:
                fills += self._nested_plain_fill(actual, req, r, seen)
        return fills

    def _nested_plain_fill(
            self, actual: TpyType, req: '_MethodRequirement',
            member: FunctionInfo, seen: 'set[tuple[TpyType, NominalType]]',
    ) -> 'list[tuple[TpyType, FunctionInfo, NominalType]]':
        """`plain_readonly_fill` inside the conformance member `member` of
        `actual` asks to meet `req`: its return at the required one, each
        required parameter at its own, and a class-shadowed bound."""
        fills: list[tuple[TpyType, FunctionInfo, NominalType]] = []
        pairs: list[tuple[TpyType, TpyType]] = [
            (member.return_type, req.return_type)]
        pairs += [(rp.type, mp.type) for rp, mp in zip(req.params, member.params)]
        for sub, sup in pairs:
            sub = unwrap_own(unwrap_readonly(unwrap_ref_type(sub)))
            for slot in self.protocol_slots(member, sup):
                fills += self.plain_readonly_fill(sub, slot, seen)
        record_info = self.ctx.registry.get_record_for_type(actual)
        if record_info is None:
            return fills
        subst = self.type_ops.build_type_substitution(actual)
        definer = self.ctx.registry.mro_method_definer(record_info, req.name)
        params = (definer[1].type_params if definer is not None
                  else record_info.type_params)
        origin = member.root
        for tp, bound in (origin.type_param_bounds or {}).items():
            concrete = subst.get(tp) if subst and tp in params else None
            if not (isinstance(concrete, TpyType)
                    and isinstance(bound, NominalType)
                    and is_protocol_type(bound)):
                continue
            fills += self.plain_readonly_fill(
                unwrap_own(concrete), self.substituted_bound(bound, subst),
                seen)
        return fills

    def _substituted_overloads(
        self, actual: TpyType, method_name: str,
    ) -> list[tuple[FunctionInfo, FunctionInfo]]:
        """Every overload of record or builtin `actual`'s method
        `method_name` (inherited ones included), each with its signature
        substituted at `actual`, whose parameters the class bounds its
        definer shadows admit at `actual`."""
        record_info = self.ctx.registry.get_record_for_type(actual)
        if record_info is None:
            return []

        overloads, type_subst = self.lookup_record_method_overloads(record_info, method_name)
        if not overloads:
            return []

        # Build instance-level type substitution
        instance_subst = self.type_ops.build_type_substitution(actual)
        if instance_subst:
            if type_subst:
                # Merge: resolve inherited params through instance params
                combined = {**instance_subst}
                for k, v in type_subst.items():
                    combined[k] = self.type_ops.substitute_type_params(v, instance_subst) if isinstance(v, TpyType) else v
                type_subst = combined
            else:
                type_subst = instance_subst

        # Transitively resolve TypeParamRef chains (e.g., Base.T->Mid.U->Child.V->int32)
        if type_subst:
            changed = True
            while changed:
                changed = False
                for k, v in type_subst.items():
                    if isinstance(v, TypeParamRef) and v.name in type_subst and type_subst[v.name] is not v:
                        type_subst[k] = type_subst[v.name]
                        changed = True

        # Class-shadowed method type-param bounds: `def m[T: Bound](...)`
        # on `class C[T]` is "callable only when class T satisfies Bound",
        # so Box[NotHashable] should NOT conform to Hashable just because
        # Box has __hash__. type_subst has its TypeParamRef chains already
        # resolved above, so multi-level inheritance sees the concrete T.
        # The bound shadows the params of the class defining the
        # method (an inherited one's: list's `T` under `GL[U]`).
        definer = self.ctx.registry.mro_method_definer(
            record_info, method_name)
        definer_params = (definer[1].type_params if definer is not None
                          else record_info.type_params)
        return [(method,
                 self.type_ops.substitute_method_type_params(method, type_subst)
                 if type_subst else method)
                for method in overloads
                if not (type_subst and find_method_class_param_bound_violation(
                    method, definer_params, type_subst, self,
                ) is not None)]

    def type_has_field_with_type(self, actual: TpyType, field_name: str, expected_type: TpyType) -> bool:
        """Check if a type has a field with the expected type: a record's
        own, or a protocol's effective one (`collect_protocol_fields`) at
        its type arguments."""
        if is_protocol_type(actual) and isinstance(actual, NominalType):
            protocol_info = protocol_info_of(actual)
            type_subst = type_param_subst(actual, protocol_info)
            for name, field_type in self.collect_protocol_fields(protocol_info):
                if name == field_name:
                    return (self.type_ops.substitute_types(field_type, type_subst)
                            if type_subst else field_type) == expected_type
            return False
        if isinstance(actual, NominalType) and actual.is_record:
            record = self.ctx.registry.get_record_for_type(actual)
            if record:
                return (self._record_field_type(actual, record, field_name)
                        == expected_type)
        return False

    def _record_field_type(self, actual: TpyType, record: RecordInfo,
                           field_name: str) -> TpyType | None:
        """The type of `record`'s field `field_name` at `actual`'s type
        arguments, or None when it has no such field."""
        type_subst = self.type_ops.build_type_substitution(actual)
        for fld in record.fields:
            if fld.name == field_name:
                return self.type_ops.field_type_at(fld.type, type_subst)
        return None

    def _protocol_type_matches(self, actual: TpyType, expected: TpyType) -> bool:
        """Check if an actual method type matches the expected protocol type.

        Exact match, Own[T] unwrapping, protocol-safe coercion (e.g. StrView -> str),
        or conformance to a protocol return type.
        """
        if actual == expected:
            return True
        # SelfType in actual matches when expected is the record type (Self -> MyType)
        if isinstance(actual, SelfType) and isinstance(expected, NominalType):
            return True
        # Generic Self: MyType[T] matches bare MyType (unparameterized Self substitution)
        if (isinstance(actual, NominalType) and isinstance(expected, NominalType)
                and same_class(actual, expected) and not expected.type_args):
            return True
        # Unwrap ownership/const/ref wrappers: Own[T], readonly[T], and Ref[T]
        # all satisfy protocol -> T. Ref[T] arises from make_ref on non-value
        # return types; the reference is transparent for protocol conformance.
        if isinstance(actual, (OwnType, ReadonlyType, RefType)):
            unwrapped = actual.wrapped
        else:
            unwrapped = actual
        if unwrapped != actual and unwrapped == expected:
            return True
        # A `-> None` method carries VoidType while an explicit `None` type
        # arg substitutes NoneType -- both spell the same "no value" contract.
        if is_void_like_type(unwrapped) and is_void_like_type(expected):
            return True
        if is_protocol_safe_coercion(actual, expected):
            return True
        # Allow BigInt where a fixed int is expected (e.g. __len__() -> int
        # satisfies Sized which expects -> int32). The C++ side uses
        # std::convertible_to<int32_t> so the implicit conversion is safe.
        if is_fixed_int_type(expected) and is_big_int_type(unwrapped):
            return True
        # Inherited method return type: actual is a parent of expected.
        # e.g. Counter.__iter__() -> Counter inherited by DoubleCounter,
        # checked against Iterator[T] which expects __iter__() -> Self
        # (= DoubleCounter). Counter is a valid supertype.
        if self.ctx.registry.is_subclass_of(expected, unwrapped):
            return True
        # If expected is a protocol, check if actual conforms to it
        if is_protocol_type(expected) and isinstance(expected, NominalType):
            return self.type_conforms_to_protocol(unwrapped, expected)
        return False

    def _requires_only_bool(self, info: 'ProtocolInfo') -> bool:
        """Whether protocol `info` (its parents included) requires exactly
        `__bool__(self) -> bool` -- the one member None and an int-valued
        enum member provide here."""
        methods = self.collect_protocol_methods(info)
        return (bool(methods) and not self.collect_protocol_fields(info)
                and all(m.name == "__bool__" and not m.params
                        and isinstance(m.return_type, TpyType)
                        and is_bool_type(m.return_type)
                        for m in methods))

    def collect_protocol_methods(self, protocol_info: 'ProtocolInfo | None'
                                 ) -> list[MethodSignature]:
        """The protocol's methods, its parents' included, in its own
        type-parameter scope (`protocol_method_list`)."""
        return ([] if protocol_info is None
                else self.protocol_method_list(protocol_info))

    def collect_protocol_fields(self, protocol_info: 'ProtocolInfo | None',
                                ) -> list[tuple[str, TpyType]]:
        """The protocol's fields, its parents' included: per name the first
        declaration along its method resolution order, substituted as in
        `collect_protocol_methods`."""
        if protocol_info is None:
            return []
        return protocol_effective_fields(protocol_info,
                                         self.type_ops.substitute_types)

    def bound_requirement(
        self, method_sig: 'MethodSignature', type_subst: dict[str, TpyType],
    ) -> tuple[list[tuple[str, TpyType]], TpyType, str | None, list, int,
               int | None]:
        """Requirement `method_sig` as a call binds it by `type_subst`
        (`protocol_method_declaration`): (params, return_type, cpp_template,
        param_defaults, num_posonly_params, keyword_only_start), `Self` and
        the protocol's type parameters substituted."""
        method_name = method_sig.name
        params = [
            (pname, self.type_ops.substitute_types(ptype, type_subst))
            for pname, ptype in method_sig.params
        ]
        return_type = call_result_form(
            self.type_ops.substitute_types(method_sig.return_type, type_subst))
        cpp_template = method_sig.cpp_template
        # .py protocols don't have cpp templates; use dunder map
        if cpp_template is None:
            cpp_template = get_dunder_cpp_template(method_name)
        return (params, return_type, cpp_template,
                method_sig.param_defaults,
                method_sig.num_posonly_params,
                method_sig.keyword_only_start)

    def protocol_method_declaration(
        self,
        protocol: NominalType,
        method_name: str,
        self_type: TpyType | None = None,
    ) -> 'tuple[MethodSignature, dict[str, TpyType]] | None':
        """The declaration of `protocol`'s method `method_name` (its own or
        inherited, `collect_protocol_methods`) and the substitution a call
        on `protocol` binds it by: `Self` (`self_type`, else the protocol)
        and the protocol's type parameters. None if not found."""
        actual_self = self_type if self_type is not None else protocol
        protocol_info = protocol_info_of(protocol)
        if protocol_info is None:
            return None
        for method_sig in self.collect_protocol_methods(protocol_info):
            if method_sig.name == method_name:
                type_subst: dict[str, TpyType] = {"Self": actual_self}
                if protocol_info.type_params and protocol.type_args:
                    type_subst.update(dict(zip(protocol_info.type_params,
                                               protocol.type_args)))
                return method_sig, type_subst
        return None

    def requirement_root(
        self, protocol: NominalType, method_name: str,
        self_type: TpyType | None = None,
    ) -> 'tuple[FunctionInfo, RequirementBinding] | None':
        """The root a call of `protocol`'s method `method_name` on a
        receiver of `self_type` (`protocol_method_declaration`) views, with
        the bound signature (`bound_requirement`) its views are built from:
        the requirement as the reached protocol declares it at its type
        arguments and `Self`, as a hand-written protocol over those types
        declares it. None if not found.

        Built per call, never memoized: `TypeParamRef` equality is name and
        kind only, so a root keyed by types would be shared between two
        generics' equal-named binders."""
        info = protocol_info_of(protocol)
        if info is None:
            return None
        found = self.protocol_method_declaration(protocol, method_name,
                                                 self_type)
        if found is None:
            return None
        method_sig, _ = found
        written = _requirement_as_written(protocol, method_name)
        bound = self.bound_requirement(*found)
        root = _requirement_info(
            method_name, bound,
            declared_readonly=requirement_whole_readonly(method_sig, info),
            # A protocol method cannot declare @error_return, so only the
            # implicit one applies; it names the builtin, never a shadowing record.
            error_return_type=(f"builtins.{implicit}"
                               if (implicit := implicit_error_return(method_name))
                               else None),
            declaring_module=(written[0].module or "__main__"
                              if written is not None else None),
            undeclared_params=undeclared_requirement_params(protocol,
                                                            method_name),
        )
        return root, bound

    def lookup_protocol_method_return(
        self,
        protocol: NominalType,
        method_name: str,
        arg_types: list[TpyType],
    ) -> TpyType | None:
        """Look up a method's return type in a protocol, checking argument compatibility.

        For protocol-typed values, we use the protocol's method signatures.
        Self in the protocol is bound to the protocol itself (not a concrete type).

        Returns the method's return type if found and args match, None otherwise.
        """
        protocol_info = protocol_info_of(protocol)
        if protocol_info is None:
            return None

        # Build type substitution: Self -> the protocol type itself, plus type params
        type_subst: dict[str, TpyType] = {"Self": protocol}
        if protocol_info.type_params and protocol.type_args:
            type_subst.update(dict(zip(protocol_info.type_params, protocol.type_args)))

        for method_sig in self.protocol_method_list(protocol_info):
            if method_sig.name == method_name:
                # Check argument count
                if len(method_sig.params) != len(arg_types):
                    return None

                # Check argument types (recursively substituting Self and
                # type params), each parameter as declared: a readonly
                # argument meets one readonly by declaration.
                whole = requirement_whole_readonly(method_sig, protocol_info)
                for (_, ptype), arg_type in zip(method_sig.params, arg_types):
                    expected = declared_param(
                        self.type_ops.substitute_types(ptype, type_subst), whole)
                    given = declared_param(arg_type, False)
                    if (expected.core != given.core
                            or not declared_param_takes(expected, given)):
                        return None

                # Return type (recursively substituting Self and type params)
                return call_result_form(
                    self.type_ops.substitute_types(method_sig.return_type, type_subst))

        return None

    def lookup_record_field(self, record_info: RecordInfo, field_name: str) -> FieldInfo | None:
        """Look up a field in a record, including inherited fields.

        For generic parent classes, substitutes type parameters with concrete types.
        E.g., if Container[T] has field `value: T` and IntContainer extends Container[int32],
        looking up `value` on IntContainer returns FieldInfo with type int32.
        """
        found = self._find_record_field(record_info, field_name)
        if found is None:
            return None
        anc_type, anc_info, fld = found
        type_subst = (self.get_parent_type_subst(anc_type, anc_info)
                      if anc_type is not None else None)
        if type_subst:
            # Preserve every other FieldInfo fact (native_name, loc,
            # ...) -- only the type is substituted.
            return dataclasses.replace(
                fld, type=self.type_ops.field_type_at(fld.type, type_subst))
        return fld

    def declaring_record_field(
        self, record_info: RecordInfo, field_name: str,
    ) -> tuple[RecordInfo, FieldInfo] | None:
        """The record declaring `record_info`'s field `field_name` -- itself
        or an ancestor -- with the field as that record spells it."""
        found = self._find_record_field(record_info, field_name)
        return None if found is None else (found[1], found[2])

    def _find_record_field(
        self, record_info: RecordInfo, field_name: str,
    ) -> tuple[TpyType | None, RecordInfo, FieldInfo] | None:
        """The field `field_name` where `record_info`'s MRO first declares
        it: the ancestor's type as `record_info` names it (None for
        `record_info` itself), its record, and the field unsubstituted."""
        for fld in record_info.fields:
            if fld.name == field_name:
                return None, record_info, fld
        for anc_type, anc_info in self.ctx.registry.iter_mro_entries(
                record_info, fields_only=True):
            inherited = next((f for f in anc_info.fields if f.name == field_name), None)
            if inherited is not None:
                return anc_type, anc_info, inherited
        return None

    def find_field_parent_branches(
        self, record_info: RecordInfo, field_name: str
    ) -> list[str]:
        """Return the names of direct parents whose MRO reaches `field_name`.

        Used to detect same-name ambiguity across multi-base inheritance: when
        the child doesn't declare the field itself and more than one direct
        parent's MRO contributes it, unqualified access is ambiguous and the
        user must disambiguate via `BaseN.field`.
        """
        result: list[str] = []
        for parent_type in record_info.parents:
            parent_info = self.ctx.registry.get_record_for_type(parent_type)
            if parent_info is None:
                continue
            if self.lookup_record_field(parent_info, field_name) is not None:
                result.append(parent_info.name)
        return result

    def find_class_constant_parent_branches(
        self, record_info: RecordInfo, field_name: str
    ) -> list[str]:
        """Class-constant counterpart to `find_field_parent_branches`."""
        result: list[str] = []
        for parent_type in record_info.parents:
            parent_info = self.ctx.registry.get_record_for_type(parent_type)
            if parent_info is None:
                continue
            if self.ctx.registry.find_class_constant_owner(parent_info, field_name) is not None:
                result.append(parent_info.name)
        return result

    def lookup_record_method(self, record_info: RecordInfo, method_name: str, *,
                             readonly_receiver: bool = False) -> FunctionInfo | None:
        """Look up a method in a record, including inherited methods.

        For generic parent classes, substitutes type parameters with concrete types.
        E.g., if Container[T] has method `get() -> T` and IntContainer extends Container[int32],
        looking up `get` on IntContainer returns FunctionInfo with return type int32.

        Supports inheritance from both user-defined classes and builtin types.
        Delegates to lookup_record_method_overloads and returns the first
        overload -- for a `readonly_receiver`, the const clone of an
        `@auto_readonly` pair, which C++ runs on it as an explicit call's
        overload resolution picks it.
        """
        overloads, type_subst = self.lookup_record_method_overloads(record_info, method_name)
        if not overloads:
            return None
        method = overloads[0]
        if readonly_receiver and method.is_auto_readonly_mutable_clone:
            method = next((m for m in overloads
                           if m.declared_readonly
                           and not m.is_auto_readonly_mutable_clone
                           and len(m.params) == len(method.params)), method)
        return self.type_ops.substitute_method_type_params(method, type_subst) if type_subst else method

    def lookup_record_property(self, record_info: RecordInfo, prop_name: str) -> 'PropertyInfo | None':
        """Look up a property by name, including inherited properties.

        For generic parent classes, substitutes type parameters in the
        inherited property's accessor signatures with concrete types, from
        the MRO entry that declares it. Without it a subclass of an
        instantiation (class Sub(Holder[int32, Rec])) reads an inherited
        `-> K` getter with K unsubstituted.
        """
        prop = record_info.properties.get(prop_name)
        if prop:
            return prop
        for anc_type, anc_info in self.ctx.registry.iter_mro_entries(record_info):
            inherited = anc_info.properties.get(prop_name)
            if not inherited:
                continue
            type_subst = self.get_parent_type_subst(anc_type, anc_info)
            return self.type_ops.substitute_property(inherited, type_subst)
        return None

    def lookup_record_method_overloads(
        self, record_info: RecordInfo, method_name: str
    ) -> tuple[list[FunctionInfo], dict[str, TpyType | int] | None]:
        """Look up all overloads for a method in a record, including inherited methods.

        Returns (overloads, type_subst) where type_subst should be applied to
        substitute parent type parameters with concrete types: None for the
        record's own method, the declaring ancestor's (empty for a
        non-generic one) for an inherited one.

        For inherited methods from builtin types with multiple overloads (like pop()),
        this returns all overloads so proper overload resolution can be done.
        """
        # Multi-base conflict-check in registration ensures we don't silently pick between
        # two conflicting definitions here, so first-match-wins is safe.
        found = self.ctx.registry.mro_method_definer(record_info, method_name)
        if found is None:
            return ([], None)
        owner_type, owner = found
        return (owner.get_method_overloads(method_name),
                self.get_parent_type_subst(owner_type, owner)
                if owner_type is not None else None)

    def is_dynamic_protocol_member(self, record_info: RecordInfo,
                                   method_name: str) -> bool:
        """True iff method_name appears in a @dynamic protocol implemented by
        the record or any ancestor (transitively): such a method is emitted
        as `override` on a virtual slot, so a base reference dispatches it
        dynamically."""
        return self.dynamic_protocol_of_member(record_info, method_name) is not None

    def protocol_vtable(self, protocol_info: 'ProtocolInfo | None') -> Vtable:
        """The virtuals of @dynamic `protocol_info`'s C++ class
        (`dynamic_vtable`), memoized per protocol once
        `declarations_settled`."""
        return self._protocol_vtable(protocol_info)[0]

    def protocol_slot_conflict(self, protocol_info: 'ProtocolInfo'
                               ) -> SlotConflict | None:
        """The first two @dynamic declarations `protocol_info` combines
        that disagree, or None."""
        return self._protocol_vtable(protocol_info)[1]

    def _protocol_vtable(self, protocol_info: 'ProtocolInfo | None'
                         ) -> tuple[Vtable, SlotConflict | None]:
        if protocol_info is None:
            return {}, None
        qname = protocol_info.qualified_name()
        cached = self._protocol_vtables.get(qname)
        if cached is not None:
            return cached
        # A malformed parent cycle (rejected elsewhere) must terminate.
        if qname in self._vtables_in_progress:
            return {}, None
        self._vtables_in_progress.add(qname)
        try:
            result = dynamic_vtable(protocol_info, self.type_ops,
                                    self.protocol_vtable, self.protocol_method_list)
        finally:
            self._vtables_in_progress.discard(qname)
        if self.declarations_settled:
            self._protocol_vtables[qname] = result
        return result

    def protocol_method_list(self, protocol_info: 'ProtocolInfo') -> list[MethodSignature]:
        """The protocol's effective members (`protocol_methods`) in its own
        type-parameter scope, memoized on the compiler (`protocol_cache`)
        until a protocol registers."""
        cache = protocol_cache("methods", protocol_info)
        if cache is not None and None in cache:
            return cache[None]
        result = protocol_methods(protocol_info, self.type_ops)
        if cache is not None:
            cache[None] = result
        return result

    def record_vtable(self, record_info: RecordInfo) -> Vtable:
        """The @dynamic virtuals `record_info`'s C++ class inherits, one per
        method name: its parent classes' and those of the @dynamic
        protocols it implements, each at the class's type arguments.
        Memoized per record once `declarations_settled`."""
        return self._record_vtable(record_info)[0]

    def record_slot_conflict(self, record_info: RecordInfo) -> SlotConflict | None:
        """The first two @dynamic declarations `record_info` combines that
        disagree and that no parent class already combines, or None."""
        return self._record_vtable(record_info)[1]

    def _record_vtable(self, record_info: RecordInfo
                       ) -> tuple[Vtable, SlotConflict | None]:
        cached = self._record_vtables.get(record_info)
        if cached is not None:
            return cached
        sources: list[Vtable] = []
        for proto in record_info.implemented_protocols:
            proto_info = protocol_info_of(proto)
            if proto_info is None or not proto_info.is_dynamic:
                continue
            sources.append(at_reference(
                self.protocol_vtable(proto_info), proto, proto_info, self.type_ops))
        for parent in record_info.parents:
            parent_info = self.ctx.registry.get_record_for_type(parent)
            if parent_info is not None and parent_info is not record_info:
                sources.append(at_reference(
                    self.record_vtable(parent_info), parent, parent_info,
                    self.type_ops))
        result = merge_vtables(sources)
        if self.declarations_settled:
            self._record_vtables[record_info] = result
        return result

    def dynamic_protocol_of_member(self, record_info: RecordInfo,
                                   method_name: str) -> str | None:
        """The name of the @dynamic protocol declaring the virtual
        `method_name` of the record's class (`record_vtable`), or None."""
        slot = self.record_vtable(record_info).get(method_name)
        return slot.owner.name if slot is not None else None

    def statically_hidden(self, cls: RecordInfo, name: str,
                          base: RecordInfo) -> RecordInfo | None:
        """The class whose `name` a `base`-typed reference runs where Python
        runs `cls.name` -- the lost-override fact every hiding / override /
        upcast warning reads. None for `__init__` / `__del__`, a declared
        hide (`hides_parent_methods`), or a @dynamic protocol member."""
        reg = self.ctx.registry
        if (name in ("__init__", "__del__") or name in cls.hides_parent_methods
                or not reg.is_struct_base(cls, base)):
            return None
        found = reg.mro_method_definer(base, name)
        if found is None or self.is_dynamic_protocol_member(base, name):
            return None
        return found[1]

    def lost_override(self, child: TpyType, base: TpyType
                      ) -> tuple[str, str] | None:
        """The first method `child` overrides from its ancestor `base` that a
        `base`-typed reference still runs statically (`statically_hidden`),
        as (`'Base.m'`, `'Child.m'`): the method `base` resolves and the one
        Python would run on the object. None when there is none."""
        reg = self.ctx.registry
        sub = reg.get_record_for_type(child)
        base_rec = reg.get_record_for_type(base)
        if sub is None or base_rec is None:
            return None
        for cls in (sub, *reg.iter_ancestor_records(sub)):
            if cls is base_rec or not (cls is sub
                                       or reg.is_subclass_of_record(cls, base_rec)):
                continue
            for name in cls.methods:
                hidden = self.statically_hidden(cls, name, base_rec)
                if hidden is not None:
                    return f"{hidden.name}.{name}", f"{cls.name}.{name}"
        return self._lost_truth(sub, base_rec)

    def _lost_truth(self, sub: RecordInfo, base: RecordInfo
                    ) -> tuple[str, str] | None:
        """The truth test a `base`-typed reference runs where Python runs
        `sub`'s own (`TypeRegistry.truth_definer`, over each side's MRO): a subclass's
        `__bool__` over a base that tests `__len__` (a str or bytes
        subclass), a `__bool__` / `__len__` over a base with none, one a
        second base (a mixin) brings in. A @dynamic protocol member
        dispatches, so it is not lost."""
        reg = self.ctx.registry
        ours = reg.truth_definer(sub)
        if ours is None:
            return None
        method, definer, _ = ours
        theirs = reg.truth_definer(base)
        their_definer = theirs[1] if theirs is not None else None
        if (their_definer is definer
                or self.is_dynamic_protocol_member(base, method)):
            return None
        if (theirs is not None and theirs[0] == method
                and reg.is_subclass_of_record(definer, base)):
            # The same dunder overridden below `base`: the ordinary override
            # walk above.
            return None
        base_def = (f"{theirs[1].name}.{theirs[0]}" if theirs is not None
                    else "the default truth test (True)")
        return base_def, f"{definer.name}.{method}"

    def get_parent_type_subst(
        self, parent_type: TpyType, parent_info: RecordInfo
    ) -> dict[str, TpyType | int]:
        """Build substitution map from parent's type parameters to concrete type args.

        For NominalType parents (user or module), extracts type args directly.
        For non-NominalType parents (etc.), uses extract_type_params.
        """
        if not parent_info.type_params:
            return {}

        if isinstance(parent_type, NominalType):
            if not parent_type.type_args:
                return {}
            return dict(zip(parent_info.type_params, parent_type.type_args))
        return builtin_modules.extract_type_params(parent_type)

    def resolve_ancestor_instantiation(
        self, current_rec: RecordInfo, ancestor_info: RecordInfo,
    ) -> tuple[TpyType, dict[str, TpyType | int]]:
        """The instantiation of `ancestor_info` that `current_rec` inherits,
        spelled in `current_rec`'s own type parameters (its MRO entry, see
        `compute_mro_ancestors`), plus the substitution from the ancestor's
        parameters to it. Falls back to an unparameterized nominal when the
        ancestor is not in the MRO."""
        parent_type: TpyType = record_owner(ancestor_info)
        hit = self.ctx.registry.ancestor_entry(current_rec, parent_type)
        if hit is not None and hit[0] > 0:
            parent_type = hit[1]
        return parent_type, self.get_parent_type_subst(parent_type, ancestor_info)

    def ancestor_subst_at(
        self, ancestor_subst: dict[str, TpyType | int],
        type_subst: dict[str, TpyType | int],
    ) -> dict[str, TpyType | int]:
        """An ancestor's substitution (`resolve_ancestor_instantiation`,
        spelled in the child's type parameters) at a child instantiation
        `type_subst`: the map to the ancestor's instance (`ancestor_instance`)
        at that instantiation."""
        if not type_subst:
            return dict(ancestor_subst)
        # An `N: int` param's binding is a plain int -- nothing to substitute.
        return {k: (self.type_ops.substitute_type_params(v, type_subst)
                    if isinstance(v, TpyType) else v)
                for k, v in ancestor_subst.items()}

    def subprotocol_conformance_issues(
        self, protocol_info: 'ProtocolInfo',
    ) -> tuple[NominalType, list[str]] | None:
        """The first parent protocol `protocol_info` names that it is no
        substitute for, with why: a protocol is usable wherever each protocol
        it names is, so its effective members and fields are held to each
        parent's at the arguments it names, by the member rule a class
        naming that parent is held to -- `Self` there met only by `Self`.
        Marker and concrete-type predicates (`ValueType`, `Default`, ...)
        are inherited, not checked. None when it substitutes for each."""
        subject = NominalType(
            protocol_info.name,
            # Keep each param's declared bound: a member typed `T` meets a
            # parent's `HasN` only through `T: HasN`.
            tuple(TypeParamRef(p, bound=protocol_info.type_param_bounds.get(p),
                               **({"kind": protocol_info.type_param_kinds[i]}
                                  if i < len(protocol_info.type_param_kinds) else {}))
                  for i, p in enumerate(protocol_info.type_params)),
            is_protocol=True, _module_qname=protocol_info.qualified_name(),
            is_dynamic_protocol=protocol_info.is_dynamic)
        for parent in protocol_info.parent_protocols:
            issues = self.get_protocol_conformance_issues(subject, parent,
                                                          bind_self=False)
            if issues:
                return parent, issues
        return None

    def get_protocol_conformance_issues(self, actual: NominalType, protocol: NominalType,
                                        *, bind_self: bool = True) -> list[str]:
        """Human-readable list of conformance issues of a record, or of a
        protocol (`bind_self` False for a sub-protocol's declaration
        check), against a protocol.

        Distinguishes genuinely-absent methods from methods that exist with a
        wrong signature (wrong return type, wrong params, or missing @readonly).
        Each entry is a short phrase describing one reason the subject does
        not conform.
        """
        if (not is_protocol_type(actual)
                and self.ctx.registry.get_record_for_type(actual) is None):
            return []
        protocol_info = protocol_info_of(protocol)
        if protocol_info is None:
            return []
        type_subst = self._requirement_subst(actual, protocol, protocol_info,
                                             bind_self)
        if type_subst is None:
            return []

        issues: list[str] = []
        if _own_arg_dynamic_adapter(actual, protocol, self.ctx.registry):
            issues.append(
                f"'{actual}' takes an `Own[...]` type argument, and a class "
                f"at one does not conform to a @dynamic protocol "
                f"structurally yet; use the class at the bare type argument, "
                f"or declare '{protocol.name}' as its base")
            return issues
        for req in self._method_requirements(actual, protocol, protocol_info,
                                             bind_self) or ():
            if not self.type_has_method_with_signature(actual, req,
                                                       bind_self=bind_self):
                issues.append(self._describe_method_mismatch(
                    actual, req, bind_self, protocol))
        for field_name, field_type in self.collect_protocol_fields(protocol_info):
            expected_type = self.type_ops.substitute_types(field_type, type_subst)
            if not self.type_has_field_with_type(actual, field_name, expected_type):
                issues.append(f"field '{field_name}: {expected_type}' missing or has wrong type")
        return issues

    def _describe_method_mismatch(self, actual: TpyType,
                                  req: '_MethodRequirement',
                                  bind_self: bool = True,
                                  protocol: 'NominalType | None' = None) -> str:
        """Explain why type_has_method_with_signature returned False for one method."""
        method_name = req.name
        expected_sig = self._format_method_signature(
            method_name, req.params, req.return_type, req.readonly)
        if self._hands_over_lent_step(actual, req):
            return (f"method '{method_name}' hands over its step, where "
                    f"'{expected_sig}' lends it")

        if is_protocol_type(actual):
            member = self._protocol_member_at(actual, method_name, bind_self)
            if member is None:
                return f"missing method '{expected_sig}'"
            members = [member]
        else:
            record_info = self.ctx.registry.get_record_for_type(actual)
            if record_info is None:
                return f"missing method '{expected_sig}'"
            overloads, inherited_subst = self.lookup_record_method_overloads(
                record_info, method_name)
            if not overloads:
                return f"missing method '{expected_sig}'"

            # Apply inherited-method substitution so that overloads inherited
            # from a generic parent (e.g. `Container[int32]` giving a method
            # returning `T`) render the concrete `int32` rather than the raw
            # `T` placeholder in the diagnostic.
            def subst(t: TpyType) -> TpyType:
                return (self.type_ops.substitute_types(t, inherited_subst)
                        if inherited_subst else t)
            members = [([dataclasses.replace(p, type=subst(p.type)) for p in m.params],
                        subst(m.return_type), _meets_readonly(m))
                       for m in overloads]
            if req.readonly and protocol is not None:
                plain = [m for m, r in self._substituted_overloads(actual, method_name)
                         if not _meets_readonly(r)
                         and self._member_meets(actual, r.params, r.return_type,
                                                True, req, params_whole=True)]
                if plain and not self._matching_overloads(actual, req):
                    return readonly_requirement_hint(
                        record_info.name, plain[0], protocol.name,
                        defined_in_library(self.ctx, plain[0]))

        actual_desc = " / ".join(
            f"'{self._format_method_signature(method_name, params, ret, ro)}'"
            for params, ret, ro in members)
        reason = self._mismatch_hint(members, req, protocol)
        return (
            f"method '{method_name}' has wrong signature: expected '{expected_sig}', "
            f"got {actual_desc}" + (f" -- {reason}" if reason else "")
        )

    def _mismatch_hint(self, members: list[tuple[list[ParamInfo], TpyType, bool]],
                       req: '_MethodRequirement',
                       protocol: 'NominalType | None') -> str | None:
        """Why a single member fails `req` where its rendering does not say
        it: a `-> Self` narrowed to a named type, or the call shape's
        dropped default (`_call_shape_mismatch`)."""
        if len(members) != 1:
            return None
        params, ret, readonly = members[0]
        if (isinstance(unwrap_ref_type(req.return_type), SelfType)
                and not isinstance(unwrap_ref_type(ret), SelfType)):
            return "keep '-> Self'"
        # A member readonly here declares its parameters as `@readonly`
        # would (`_meets_readonly`).
        found = self._call_shape_mismatch(params, req.params, readonly,
                                          req.readonly)
        if found is not None and found[0] == "default":
            owner = f" by '{protocol}'" if protocol is not None else ""
            return f"the default of parameter '{found[1].name}' is required{owner}"
        return None

    def _format_method_signature(
        self, name: str, params: list[ParamInfo], return_type: TpyType, readonly: bool,
    ) -> str:
        """Short signature string for diagnostic messages: a defaulted
        parameter shows `= ...`, keyword-only ones follow a `*`."""
        prefix = "@readonly " if readonly else ""
        parts: list[str] = []
        star = False
        for p in params:
            if p.is_variadic:
                parts.append(f"*{p.type}")
                star = True
                continue
            if p.is_kwargs:
                parts.append(f"**{p.type}")
                continue
            if p.keyword_only and not star:
                parts.append("*")
                star = True
            text = f"{p.name}: {p.type}" if p.keyword_only else str(p.type)
            parts.append(f"{text} = ..." if p.has_default else text)
        param_part = ", ".join(["self", *parts])
        return f"{prefix}def {name}({param_part}) -> {return_type}"
