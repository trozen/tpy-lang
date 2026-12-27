"""The one conversion boundary: how a lowered source reaches a slot.

`convert(expr, slot, types)` answers, for a source already lowered (its
facts stamped on the node as `expr.source`) and the place it lands in (a
`Slot`), whether it passes as it renders, is lifted or copied into the
slot's storage form, moves, or has no conversion here. The answer is read
off three things only: the SOURCE facts, the SLOT description, and the TYPE
relation between them (same type, an Optional's inner / a union's member
the slot's own assignment absorbs, the view of an owned buffer, a record
upcast). Nothing here asks which sink is converting, what kind of
expression the source was, or what the lowering context holds: a sink
that needs another answer is missing a source or slot fact, and the fact
goes where it is decided, not into a branch here.

Copy warnings are sema's; the conversion emits none. A refusal is a
`Refuse` whose key the sink files under its own family
(`field_write.` + `lift.borrow`).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Iterable, NoReturn
from enum import Enum, auto

from ...sema.alias_rebind import (bare_tuple, is_reference_leaf, leaves_at,
                                  reference_paths)
from ...sema.context import ElemPath, paths_overlap
from ...sema.dyn_erasure import dyn_forward_ok
from ...sema.landings import landing_exempt, renders_as, union_members
from ...codegen_cpp.numeric_literals import render_int_literal_value
from ...type_def_registry import (is_big_int_type, is_fixed_int_type,
                                  record_info_of)
from ...sema.own_copy import contains_reference_type
from ...sema.source_records import Disposition
from ...type_def_registry import has_view_param_form, owned_from_view_explicit
from ...typesys import (union_borrow_form, readonly_access,
    AliasRef,
    open_type_param,
    generic_opt_trait_type,
    generic_opt_trait_cpp,
    open_none_type,
    by_value_optional_payload,
    contains_type_param,
    UnownedParam,
    peel_slot,
    FloatLiteralType,
    param_takes_ownership,
    INT32,
    holds_borrowing_view,
    IntLiteralType,
    is_dyn_protocol,
    is_protocol_type,
    lands_in_indirection,
    lands_in_view_member,
    LiteralType,
    NoneType,
    OptionalType,
    RefType,
    pointer_repr_optional,
    PtrType,
    ReadonlyType,
    RecursiveAliasInstanceType,
    Representation,
    TpyType,
    TupleType,
    TypeParamRef,
    UnionType,
    is_void_like_type,
    unwrap_qualifiers,
    unwrap_own,
    unwrap_readonly,
    unwrap_ref_type,
    unwrap_send_sync,
)
from ..faces import witness as _witness
from ..param_contract import Materializer
from ..nodes import (
    SeatLifetime,
    Form,
    THIRCopy,
    THIRDecayCopy,
    THIRDefaultConstruct,
    THIRInlineTemp,
    THIRExpr,
    THIRFormConvert, OpenTSink,
    THIRCoerce, UNION_MEMBER_COERCION, UNION_MEMBER_OBJECT_COERCION,
    THIRLiteral,
    THIRMove,
    THIROptionalPtrArg,
    THIROptViewArg,
    THIRUnionArgLift,
    THIRUnionConvert,
    THIRUnionSlotLift,
    UnionStep,
    THIRSubscript,
    THIRTempRead,
    BOUND_SOURCE_READ,
    THIRTupleLiteral,
)
from ..reject import ThirUnsupported, internal_error, note_detail
from ..source import (BindingForm, BindingRepr, Held, MoveRow, Source,
                      TraitAbi, copy_permitted, path_permitted,
                      tuple_elems)
from .context import (Slot, SlotConstruct, SlotHolds, SlotLifetime,
                      SlotPosition, at_landing_of, lends_elements, slot_for,
                      storage_type)
from .checks import _covariant_record_upcast_ok, _record_slice_upcast_ok
from .predicates import (
    tuple_stores_into,
    _eligible_ptr_union,
    _f1_tuple,
    _nested_storage_tuple,
    _opt_view_arg_shim,
    _resolve_pending_view,
    _resolve_plain_alias,
    _resolved_bytes_value,
    _resolved_str_value,
    _subscript_result_form,
    record_like,
)


class Effect(Enum):
    PASS = auto()         # the slot's own construction / assignment takes it
    LIFT = auto()         # borrow form -> storage form of the same value
    COPY = auto()         # a new owned value built from the source
    MOVE = auto()         # the source's storage relocates into the slot
    MATERIALIZE = auto()  # the source lands in storage the caller provides


@dataclass(frozen=True)
class StorageRequest:
    """Backing storage the caller must realize before the slot can hold
    the converted value (the caller owns placement; convert only asks)."""
    type: TpyType
    # The node of the plan's expression the storage holds, the conversion
    # reading it there (the owner a view is built over, a tuple's bound
    # source); None holds the plan's expression itself.
    held: 'THIRExpr | None' = None


@dataclass(frozen=True)
class Plan:
    expr: THIRExpr
    effect: Effect
    storage_request: StorageRequest | None = None
    # The row's name where a sink tallies it as a face of its own
    # (`<sink>.<row>` in the face registry).
    row: str | None = None
    # A COPY that constructs this type (`Source.copy_type`): `expr` is the
    # `THIRCopy`, whose C++ spelling the sink supplies (`spelled`).
    copy_type: TpyType | None = None
    # The leaves the plan copies out of existing storage -- none a moved
    # leaf authorizes -- each as its path in the converted read and the
    # type it lands in (`_copy_permitted` checks them).
    copied: tuple[tuple[ElemPath, TpyType], ...] = ()
    # The plan takes the address of the object the source names (`&(x)`):
    # a pointer slot's write of an lvalue (`PtrSlotKind.PTR_ADDR`).
    address_of: bool = False


def held_object_type(expr: THIRExpr, slot_t: TpyType, types) -> TpyType:
    """The type storage holding the argument's own object is declared at:
    at a record slot, the object's own type before any upcast
    (`Source.copy_type`), so a subclass held for a base parameter is not
    sliced. Any other slot (a union, an Optional) holds a value built
    from the argument, declared at the slot's type."""
    own = expr.uncoerced.source.copy_type
    return (own if own is not None
            and _record_slice_upcast_ok(own, slot_t, types) else slot_t)


def spelled(plan: Plan, render) -> THIRExpr:
    """The plan's expression with the type it constructs spelled by the
    sink's type renderer: the conversion decides the construction, the sink
    knows how its module spells a type. A copy (`Plan.copy_type`) is spelled
    where it sits, under the union member it lands in; a union a parameter
    binds as a temporary of the full expression (`THIRInlineTemp`) is
    spelled whole, the one spelling of that union."""
    if plan.copy_type is None:
        return plan.expr.with_construction_spelled(render)
    return plan.expr.with_copy_spelled(render(plan.copy_type))


@dataclass(frozen=True)
class Refuse:
    """No conversion of this source into this slot. `key` is the reason
    without the sink's family prefix (`lift.borrow`); `message` the
    limitation in the user's terms, for a refusal BUGS.md tracks.
    `by_slot`: the slot's own shape takes no such source, so a sink names
    the refusal by its slot's family."""
    key: str
    message: 'str | None' = None
    by_slot: bool = False

    def reject(self, loc, family: str = "tuple.") -> NoReturn:
        """The refusal rejected under `family` + its key (the tuple
        family where the sink names none)."""
        raise ThirUnsupported(family + self.key, loc=loc,
                              message=self.message)


# What a reference slot may bind once the source is known not to die with
# its statement: existing storage or a borrow of it (a call that returns
# a reference is one). A FRESH value or a plain value never is.
_DURABLE_HELD = frozenset({Held.STORAGE, Held.BORROWED})

_FORM_WORD = {Held.BORROWED: "borrow", Held.STORAGE: "storage",
              Held.FRESH: "storage", Held.VALUE: "value"}


def _refuse_lift(held: Held) -> Refuse:
    return Refuse("lift." + _FORM_WORD[held])


def _lendable(s: Source) -> bool:
    """Whether a slot may point into the storage `s` names: storage known
    not to die with the statement. The address of a value that dies with
    it -- or whose lifetime nothing states -- would dangle."""
    return s.temporary is False and s.held in _DURABLE_HELD


def _open_val_or_ref_result(slot: 'Slot', st: TpyType
                            ) -> 'TypeParamRef | None':
    """The open `T` of a mutable `-> T` result slot (`val_or_ref_t<T>`,
    through `Send` / `Sync`), else None."""
    if not (slot.construct is SlotConstruct.RETURN
            and slot.trait is TraitAbi.VAL_OR_REF and not slot.const):
        return None
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(st)))
    return t if type(t) is TypeParamRef else None


def _name_move_takes(expr: THIRExpr, value_t: 'TpyType | None') -> bool:
    """Whether moving the name `expr` reads hands its storage over: the
    name itself, not a conversion of it (which builds a fresh value no move
    steals), nor a view (whose move is its copy)."""
    return expr.uncoerced is expr and not holds_borrowing_view(value_t)


def _statement_fresh(s: Source) -> bool:
    """A value its statement creates -- a call's owned result, a
    construction, a literal, a comprehension -- which storage holding it
    takes over without a copy; a member read off one is not."""
    return s.prvalue or (s.temporary is not False
                         and s.held in (Held.FRESH, Held.VALUE))


def _reference_param_plan(expr: THIRExpr, s: Source, slot: 'Slot',
                          st: TpyType, types) -> 'Plan | None':
    """THE row of a parameter binding its argument by reference -- a `T&`,
    and a trait's `param_val_or_ref_t<T>` at a reference instantiation. A
    mutable reference binds no prvalue: the value is
    lent as an lvalue for the call (`as_mut_lvalue`), as is any value no
    storage outlives the statement, and a fresh value the compound
    statement keeps is held there. A borrowed result names an object, which
    the reference binds as it is: a held copy would take the callee's
    writes, which the object never sees (sema refuses a readonly result
    there). None: the caller's next arm decides."""
    if slot.lifetime is not SlotLifetime.FULL_EXPRESSION:
        return None
    kept = slot.retained and _statement_fresh(s)
    held = Plan(expr, Effect.MATERIALIZE, storage_request=StorageRequest(
        held_object_type(expr, st, types)))
    if s.prvalue and not slot.const:
        return held
    if _lendable(s):
        return None
    if kept:
        return held
    if slot.const or s.held is Held.BORROWED:
        return None
    return held


def _copy_declared(s: Source, under: Source) -> bool:
    """Whether sema declared a copy of the whole read (`copy()` spells it
    or its record copies it whole)."""
    return () in copy_permitted(s) or () in copy_permitted(under)


def _copy_permitted(plan: Plan, slot: 'Slot', s: Source,
                    under: Source) -> 'ElemPath | None':
    """THE copy-permission rule: a copy of an existing object into owned
    storage is built only where `copy()` spells it or sema declared it
    (`copy_permitted`) -- CPython would hand the object itself on. The
    leaves it governs are the reference leaves (`is_reference_leaf`) the
    plan copies into a leaf the slot owns (`owned_reference_paths`, the
    record check's population): an open `T` among them too. The path of
    the first such leaf no permitted path covers; None where every copy
    is permitted."""
    permitted = (copy_permitted(s) | copy_permitted(under)
                 | _fresh(s) | _fresh(under))
    owned = owned_reference_paths(slot)
    for path, t in plan.copied:
        if (is_reference_leaf(t)
                and paths_overlap(path, owned)
                and not path_permitted(path, permitted)):
            return path
    return None


def _fresh(s: Source) -> frozenset[ElemPath]:
    """The leaves the read's record moves a new value into: copying one
    copies no existing object (`SourceRecord.fresh`)."""
    return s.record.fresh if s.record is not None else frozenset()


# --- type relations ----------------------------------------------------------

def _same_viewfam(a: TpyType, b: TpyType, types) -> bool:
    return ((_resolved_str_value(a, types) is not None
             and _resolved_str_value(b, types) is not None)
            or (_resolved_bytes_value(a, types) is not None
                and _resolved_bytes_value(b, types) is not None))


def _record_upcast(src_t: TpyType, t: TpyType, types) -> bool:
    """A record source a record slot takes by conversion: a covariant
    generic upcast (representation-preserving), or a subclass the assign
    slices (sema warns the narrowing)."""
    return (_covariant_record_upcast_ok(src_t, t, types)
            or _record_slice_upcast_ok(src_t, t, types))


def _same_type(x: 'TpyType | None', y: 'TpyType | None', types) -> bool:
    """The same type, a recursive alias's placeholder being its union."""
    if x == y:
        return True
    if x is None or y is None:
        return False
    resolve = types.registry.resolve_recursive_refs
    return resolve(x) == resolve(y)


def _slot_members(slot_t: TpyType) -> tuple[TpyType, ...]:
    """The parts a value of an Optional or union slot may be: its inner, or
    its members (a recursive alias's alternatives), each bare; none for any
    other slot."""
    if isinstance(slot_t, OptionalType):
        return (unwrap_readonly(slot_t.inner),)
    if isinstance(slot_t, (UnionType, RecursiveAliasInstanceType)):
        return tuple(unwrap_readonly(m) for m in union_members(slot_t))
    return ()


def _bare_open_t(t: TpyType) -> TpyType:
    """`t` itself, or the open `T` it names under Send / Sync / readonly
    qualifiers, which change no conversion."""
    return open_type_param(t) or t


def absorbed_member(slot_t: TpyType, src_t: 'TpyType | None',
                    types) -> TpyType:
    """The part of a slot a source of type `src_t` lands in: the slot
    itself, or -- for a source typed as an Optional's inner -- that inner,
    which `optional::operator=` absorbs; a record lands in the record slot
    it upcasts to, a str / bytes view in its owned twin (the view->owned
    copy is the member's). A union's member is never chosen here: sema
    records it at the value's boundary (`Slot.union_member`)."""
    if src_t is None or src_t == slot_t:
        return slot_t
    if not isinstance(slot_t, OptionalType):
        return slot_t
    members = _slot_members(slot_t)
    src_open = open_type_param(src_t)
    for m in members:
        if _same_type(src_t, m, types):
            return m
        m_open = open_type_param(m)
        if (src_open is not None and m_open is not None
                and src_open.name == m_open.name):
            return m_open
    for m in members:
        if _same_viewfam(src_t, m, types) or _record_upcast(src_t, m, types):
            return m
    return slot_t


def _absorbs(member_t: TpyType, rt: 'TpyType | None', types) -> bool:
    """Whether the slot's own assignment takes a value of type `rt` as it
    is: the same type, an Optional's inner, a str / bytes value into its
    owned twin, a record into its base (the assign slices -- sema warns),
    or a tuple whose still-pending literal elements take the slot's element
    types. No union takes a member value here: it is converted at the
    member's own slot (`_member_plan`)."""
    if rt is None or _same_type(rt, member_t, types):
        return True
    if isinstance(member_t, OptionalType):
        return absorbed_member(member_t, rt, types) != member_t
    if _same_viewfam(rt, member_t, types):
        return True
    if _record_upcast(rt, member_t, types):
        return True
    if is_dyn_protocol(rt) and dyn_forward_ok(rt, member_t, types):
        # An erased owner of a protocol inheriting the slot's converts
        # (`unique_ptr<Child>` -> `unique_ptr<Base>`).
        return True
    if (isinstance(rt, TupleType) and isinstance(member_t, TupleType)
            and len(rt.element_types) == len(member_t.element_types)):
        # A still-pending literal element takes its type from the slot's
        # element (pending-literal typing).
        return all(isinstance(e, (IntLiteralType, FloatLiteralType,
                                  LiteralType))
                   or _absorbs(unwrap_readonly(m), unwrap_readonly(e), types)
                   for e, m in zip(rt.element_types, member_t.element_types))
    return False


def _builds_one_member(union_t: TpyType, rt: 'TpyType | None', s: Source,
                       types, member: 'TpyType | None') -> bool:
    """Whether a value union is copy-initialized from a str / bytes source
    of type `rt` through its member's implicit construction: never from a
    view (a view parameter's read) into an owned buffer member, whose view
    constructor is explicit and whose copy would allocate unseen, nor from
    a value sema decided no `member` for (`Literal["a"] | Literal["b"]`,
    `landing_exempt`)."""
    if rt is None:
        return True
    if s.held is Held.BORROWED:
        family = [m for m in _slot_members(union_t)
                  if _same_viewfam(rt, m, types)]
        return not any(has_view_param_form(m) for m in family)
    return not (member is None and landing_exempt(union_t, rt))


def _ptr_opt(t: TpyType) -> bool:
    return pointer_repr_optional(t) is not None


def _binds(slot_t: TpyType, rt: 'TpyType | None', types) -> bool:
    """Whether a reference or pointer to `slot_t` binds an object of type
    `rt` as it is: the same type (through a plain alias), or a record
    upcast."""
    if rt is None:
        return False
    if (_resolve_plain_alias(rt, types)
            == _resolve_plain_alias(slot_t, types)):
        return True
    return _record_upcast(rt, slot_t, types)


def _to_pointer(expr: THIRExpr, s: Source, st: TpyType,
                rt: 'TpyType | None', types, *,
                const: bool = False,
                lifetime: SlotLifetime = SlotLifetime.NONE,
                member: 'TpyType | None' = None) -> Plan | Refuse:
    """A pointer slot (`T*`): a pointer-repr Optional's, or a plain
    record's. A pointer-repr Optional read in storage form (the
    `std::optional<T>` a field holds) lifts to the borrow form; already in
    borrow form (a `T*` binding, a call handing one back) it passes. A
    `T` lvalue is borrowed by address, unless its read already is the raw
    pointer; an explicit `Ptr[T]` is the pointer itself. A source the slot
    may not point into is held for a call's parameter (its `lifetime`,
    `FULL_EXPRESSION`) and refused elsewhere; a parameter spells its own
    lift and address."""
    # A recursive-union wrapper (a struct, a value type) has no pointer
    # variant: its pointer is a plain `T*`, as a record's.
    variant = union_borrow_form(st) is not None
    if isinstance(rt, NoneType) and expr.is_none_literal:
        if not (variant or _ptr_opt(st)):
            # Only a pointer-repr Optional or a pointer variant spells
            # absence as its null pointer; anywhere else (a recursive-union
            # wrapper, generic or not) the None is a value the literal
            # builds, and no pointer to it outlives the statement.
            return Refuse("borrow_source")
        # Absence: the null pointer -- the pointer variant's monostate
        # member. Only the literal: any other None-typed read has an
        # evaluation of its own to keep.
        return Plan(THIRLiteral(
            result_type=st, value=None,
            form=(Form.STORAGE if variant else Form.BORROW),
            loc=expr.loc), Effect.PASS)
    if variant:
        return _to_pointer_variant(expr, s, st, rt, types, const=const,
                                   lifetime=lifetime, member=member)
    call = lifetime is SlotLifetime.FULL_EXPRESSION
    rebind = lifetime is SlotLifetime.REBIND_STORAGE
    record_slot = not isinstance(st, OptionalType)
    if record_slot:
        # A plain record's pointer is its Optional's borrow form (`T*`).
        pointee = st
        st = OptionalType(pointee)
    else:
        pointee = unwrap_readonly(st.inner)
    if isinstance(rt, OptionalType) and _binds(pointee,
                                               unwrap_readonly(rt.inner),
                                               types):
        if rebind:
            # A fresh Optional, held whole by the rebind (it may be empty):
            # the pointer lifts off that storage.
            return Plan(expr, Effect.MATERIALIZE,
                        storage_request=StorageRequest(rt))
        if s.held is Held.STORAGE and (not s.pointer_held
                                       or s.owned_result_storage):
            if not _lendable(s):
                # The pointer into an optional that dies with the
                # statement would dangle.
                return Refuse("borrow_source")
            if call:
                # A parameter's lift of the optional it points into.
                return Plan(THIROptionalPtrArg(result_type=st, value=expr,
                                               lift=True, form=Form.BORROW,
                                               loc=expr.loc), Effect.LIFT)
            return Plan(THIRFormConvert(result_type=st, value=expr,
                                        form=Form.BORROW, is_const=const,
                                        loc=expr.loc),
                        Effect.LIFT)
        if s.held is Held.FRESH and call:
            # An optional built for the call: held for it, then lent.
            return Plan(expr, Effect.MATERIALIZE,
                        storage_request=StorageRequest(rt))
        if s.held is Held.FRESH:
            # An optional the source builds dies with the statement: no
            # pointer into it outlives the statement.
            return Refuse("borrow_source")
        return Plan(expr, Effect.PASS)
    if isinstance(rt, PtrType) and _binds(pointee,
                                          unwrap_readonly(rt.pointee), types):
        return Plan(expr, Effect.PASS)
    if s.pointer_held:
        return Plan(expr, Effect.PASS)
    if rebind and _binds(pointee, rt, types):
        # A fresh object, held by the rebind at the pointee's type (a
        # subclass object hands over its base part, as the pointee's
        # storage spells it).
        return Plan(expr, Effect.MATERIALIZE,
                    storage_request=StorageRequest(pointee))
    if not _lendable(s):
        if call and _binds(pointee, rt, types):
            # A parameter points into storage held for the call, of the
            # source's own type (a subclass object binds the base pointer).
            return Plan(expr, Effect.MATERIALIZE,
                        storage_request=StorageRequest(rt))
        # The address of a value that dies with the statement -- or whose
        # lifetime nothing states -- would dangle.
        return Refuse("borrow_source")
    if not _binds(pointee, rt, types):
        # The address of an object of another type is no pointer of this
        # one.
        return Refuse("pointee_type")
    if record_slot or not call:
        # The address of the stored object (`&(x)`).
        return Plan(THIRFormConvert(result_type=pointee, value=expr,
                                    form=Form.BORROW, is_const=const,
                                    loc=expr.loc), Effect.LIFT,
                    address_of=True)
    return Plan(THIROptionalPtrArg(result_type=st, form=Form.BORROW,
                                   value=expr, addr_of=True, loc=expr.loc),
                Effect.LIFT)


def _to_pointer_variant(expr: THIRExpr, s: Source, st: UnionType,
                        rt: 'TpyType | None', types, *,
                        const: bool = False,
                        lifetime: SlotLifetime = SlotLifetime.NONE,
                        member: 'TpyType | None' = None) -> Plan | Refuse:
    """A pointer-variant union slot (`Union<A*, B*>`). The union's own
    value read in storage form (a `Union<A, B>` field) lifts to the
    pointer variant; already in pointer form it passes, through its const
    form at a const slot (no pointer variant converts to another
    implicitly). A member's object is borrowed by address, as the
    pointer-repr Optional's pointee is; a parameter spells the variant it
    builds, since an overloaded or template callee deduces from it."""
    call = lifetime is SlotLifetime.FULL_EXPRESSION
    if lifetime is SlotLifetime.REBIND_STORAGE and rt == st:
        # A fresh union value, held whole by the rebind: the pointer
        # variant lifts off that storage.
        return Plan(expr, Effect.MATERIALIZE,
                    storage_request=StorageRequest(st))
    under = expr.uncoerced
    under_t = _bare(under.result_type)
    if under is not expr and (under.spells_literal or (
            member is not None and under_t is not None
            and under_t.is_value_type()
            and not _same_type(under_t, unwrap_readonly(member), types))):
        # A literal, or a value converted into the member sema landed it in
        # (a widened scalar), is no object a member's pointer can point at
        # (BUGS.md#ptr-union-literal-arg-as-const).
        return Refuse("borrow_source")
    if rt == st:
        if s.held is Held.FRESH and call:
            # A union built for the call (an owning result): held for it,
            # then lent, as an Optional's is.
            return Plan(expr, Effect.MATERIALIZE,
                        storage_request=StorageRequest(rt))
        if s.union_borrowed is False:
            # The union's own storage: lent through the pointer variant,
            # the const one at a const slot.
            if not _lendable(s):
                # The pointer variant into a union that dies with the
                # statement would dangle.
                return Refuse("borrow_source")
            return _lift_plan(_union_plan(expr, st, source_form=Form.STORAGE,
                                          form=Form.BORROW,
                                          const=s.const or const))
        if const and not _pointees_const(s):
            return _lift_plan(_union_plan(expr, st, source_form=Form.BORROW,
                                          form=Form.BORROW, const=True))
        return Plan(expr, Effect.PASS)
    if member is None:
        check_unlanded(st, rt, expr.loc, "lent to")
        return Refuse("borrow_source")
    if not _binds(member, rt, types):
        # No member is the object the source is (a `str` view at an owned
        # `str` member): its address is no member's pointer.
        return Refuse("borrow_source")
    if s.pointer_held:
        return Plan(expr, Effect.PASS)
    # A named value (a scalar member's local) is storage of its own.
    named = s.id_read and s.temporary is False and not s.captured
    if not (_lendable(s) or named):
        if call and rt is not None:
            # A parameter points into storage held for the call, the object
            # held at its own type and lent as the member's.
            return Plan(member_lift(expr, st, member, rt, const, types),
                        Effect.MATERIALIZE,
                        storage_request=StorageRequest(rt, held=expr))
        if s.held in (Held.VALUE, Held.FRESH):
            # A value (`1.5 * 2.0`) is no storage at all: the pointer
            # needs a slot to hold it, which no row builds here
            # (BUGS.md#ptr-union-local-binop-member-rejects).
            return Refuse("needs_slot")
        return Refuse("borrow_source")
    if call:
        return Plan(member_lift(expr, st, member, rt, const, types),
                    Effect.LIFT)
    # The address taken is of the object as the member's base.
    return Plan(THIROptionalPtrArg(
        result_type=st, form=Form.BORROW,
        value=as_member_object(expr, member, rt, const, types),
        addr_of=True, loc=expr.loc), Effect.LIFT)


def _native_nomove(m: TpyType) -> bool:
    """A `@nomove` native type: its C++ move constructor may be deleted. A
    `@nomove` TPy class always has one, which a union conversion takes.
    Read off the stub because no TypeDef fact says whether a type's C++
    move constructor exists (BUGS.md#native-deleted-move-without-nomove)."""
    rec = record_info_of(unwrap_qualifiers(m))
    return rec is not None and rec.is_native and rec.move_override is False


def _union_steps(holder: UnionType, st: UnionType, *, source_borrow: bool,
                 target_borrow: bool, move: bool
                 ) -> 'tuple[UnionStep, ...] | Refuse':
    """Per alternative of `holder`, the step its value takes from the
    source holder's form to the target's: the pair of its member's forms
    (`member_is_pointer`). A pointer stays a pointer (`PASS`), stored
    storage is borrowed (`REF`), a pointee is copied into storage (`DEREF`)
    or, where the whole-union verdict moves (`move`), moved out (`TAKE`)
    -- except a `@nomove` native member, whose C++ move constructor the
    stub declares absent, copied; a monostate passes. A member held alike
    at both holders has no step: the pair is no form conversion."""
    steps: list[UnionStep] = []
    for m in holder.members:
        allowed = UnionStep.for_member(m, holder, st,
                                       source_borrow=source_borrow,
                                       target_borrow=target_borrow)
        if not allowed:
            return Refuse("union_no_form_change")
        steps.append(UnionStep.TAKE if (move and not _native_nomove(m)
                                        and UnionStep.TAKE in allowed)
                     else allowed[0])
    return tuple(steps)


def _union_plan(expr: THIRExpr, target: TpyType, *, source_form: Form,
                form: Form, const: bool = False,
                move: bool = False) -> 'THIRUnionConvert | Refuse':
    """Union `expr`, held in `source_form` (BORROW: the pointer variant;
    STORAGE: the union's own), converted to `target` at `form` -- THE
    union-to-union conversion (storage <-> borrow, mutable -> read
    borrow), alternative by alternative (`_union_steps`); `const`: the
    target is the read borrow. The copy or move and its permission are the
    caller's whole-union verdict. The steps run over the source's DECLARED
    holder, the one its C++ spells: a narrowed read keeps its storage's
    alternatives. Such a plan, over more alternatives than the target has,
    builds no valid C++ -- `union_convert` maps no alternative by index
    onto a narrower target, so it stays a C++ build error
    (BUGS.md#none-narrowed-ptr-union-arg-ill-formed). The node records the
    holder and the source form it was planned over, so no reader
    re-derives them."""
    st = unwrap_qualifiers(target)
    held = expr.uncoerced.source
    named = (unwrap_qualifiers(held.named_type)
             if held is not None and held.named_type is not None else None)
    holder = (named if isinstance(named, UnionType)
              and set(st.members) < set(named.members) else st)
    steps = _union_steps(holder, st,
                         source_borrow=source_form is Form.BORROW,
                         target_borrow=form is Form.BORROW, move=move)
    if isinstance(steps, Refuse):
        return steps
    return THIRUnionConvert(result_type=target, value=expr, steps=steps,
                            holder=holder, source_form=source_form,
                            is_const=const, form=form, loc=expr.loc)


def _copies_object(lift: THIRUnionConvert) -> bool:
    """Whether a union conversion copies an alternative that is an object
    (`is_reference_leaf`); a copied value hands no object on."""
    return any(step is UnionStep.DEREF and is_reference_leaf(m)
               for step, m in zip(lift.steps, lift.holder.members))


def _lift_plan(lift: 'THIRUnionConvert | Refuse') -> 'Plan | Refuse':
    return lift if isinstance(lift, Refuse) else Plan(lift, Effect.LIFT)


def _planned(lift: 'THIRUnionConvert | Refuse', loc) -> THIRUnionConvert:
    """A union conversion a sink outside `convert` asked for, or its
    refusal as a reject (`ptr_union.<key>`, as the pointer-variant local
    sinks' `converted` raises)."""
    if isinstance(lift, Refuse):
        lift.reject(loc, "ptr_union.")
    return lift


def lend_held_union(held: THIRExpr, slot: Slot) -> THIRUnionConvert:
    """The borrow a pointer-variant slot takes of the union storage held
    for it -- what the same-union arm's MATERIALIZE asks for, once the
    union built for the call is held (`_to_pointer_variant`)."""
    return _planned(_union_plan(held, slot.type, source_form=Form.STORAGE,
                                form=Form.BORROW, const=slot.const), held.loc)


def copied_union(read: THIRExpr, t: UnionType) -> THIRUnionConvert:
    """`copy()` of a union name bound to its borrow form: the union's
    storage, each pointee copied. The spelled copy is the whole-union
    verdict, so no copy permission is asked; the binding admitted both
    forms, so no slot class is either."""
    return _planned(_union_plan(read, t, source_form=Form.BORROW,
                                form=Form.STORAGE), read.loc)


def union_slot_lift(union_t: UnionType, loc, *,
                    const: bool = False) -> THIRUnionSlotLift:
    """The borrow a pointer-variant local takes of the storage slot backing
    it (`__slot_N`): the same plan as any storage -> borrow conversion,
    carried on the statement, since the slot has no THIR expression.
    `const`: the local is the read borrow."""
    st = unwrap_qualifiers(union_t)
    steps = _union_steps(st, st, source_borrow=False, target_borrow=True,
                         move=False)
    if isinstance(steps, Refuse):
        steps.reject(loc, "ptr_union.")
    return THIRUnionSlotLift(target=st, steps=steps, is_const=const)


def member_lift(expr: THIRExpr, st: UnionType, member: TpyType,
                rt: 'TpyType | None', const: bool,
                types) -> THIRUnionArgLift:
    """The pointer variant a parameter spells, pointing at object `expr` as
    the member sema landed it in -- the address taken of the object as that
    member's base."""
    return THIRUnionArgLift(
        result_type=st,
        variant_cpp=(st.to_cpp_const_ptr_variant() if const
                     else st.to_cpp_ptr_variant()),
        value=as_member_object(expr, member, rt, const, types),
        member=unwrap_readonly(member), form=Form.BORROW, loc=expr.loc)


def member_ref_cpp(member: 'TpyType | None', rt: 'TpyType | None',
                   const: bool, types) -> 'str | None':
    """The reference type an object of record `rt` is lent as at a pointer
    variant: the base `member` sema landed it in (`const Mid&`); None for
    an object of the member's own class or one a covariant wrapper
    converts."""
    if member is None or rt is None:
        return None
    base = unwrap_readonly(member)
    if not _record_slice_upcast_ok(unwrap_readonly(rt), base, types):
        return None
    return f"const {base.to_cpp()}&" if const else f"{base.to_cpp()}&"


def as_member_object(expr: THIRExpr, member: 'TpyType | None',
                     rt: 'TpyType | None', const: bool,
                     types) -> THIRExpr:
    """A subclass object lent as the base `member` sema landed it in: its
    address converts to that alternative's pointer alone."""
    ref = member_ref_cpp(member, rt, const, types)
    if ref is None:
        return expr
    base = unwrap_readonly(member)
    return THIRCoerce(result_type=base, expr=expr,
                      coercion_name=UNION_MEMBER_OBJECT_COERCION,
                      wrap=f"static_cast<{ref}>({{0}})", member=base,
                      form=expr.form, source=expr.source, loc=expr.loc)


def _pointees_const(s: Source) -> bool:
    """A pointer-variant read whose pointees are const already: a const
    binding, a deep-const parameter, a `readonly` declaration."""
    return s.const or s.deep_const


def _elems_by_pointer(s: Source, src_t: TupleType) -> list[bool]:
    """Per element of a tuple source, whether it holds that element as a
    pointer into an object it does not own -- or may: a read in its borrow
    form holds an open `T` element as `val_or_ptr_t<T>`, a pointer at a
    reference instantiation."""
    if s.elems is not None:
        return [el.pointer_held for el in s.elems]
    borrow_form = s.held not in (Held.STORAGE, Held.FRESH)
    return [(s.held is Held.BORROWED
             and TupleType._element_is_pointer_repr(et))
            or (borrow_form and TupleType._element_is_val_or_ptr(et))
            for et in src_t.element_types]


def _owned_by_pointer(s: Source, src_t: 'TpyType | None',
                      slot: Slot) -> tuple[tuple[ElemPath, TpyType], ...]:
    """The leaves of the elements a slot owns that a tuple source holds
    only as a pointer: moving the tuple copies their pointees."""
    if (slot.elems is None or not isinstance(src_t, TupleType)
            or len(src_t.element_types) != len(slot.elems)):
        return ()
    return tuple(
        leaf for i, (e, p) in enumerate(zip(slot.elems,
                                            _elems_by_pointer(s, src_t)))
        if e.holds is SlotHolds.OWNS and p
        for leaf in leaves_at(e.type, (i,)))


def _owned_elem_by_pointer(s: Source, src_t: 'TpyType | None',
                           slot: Slot) -> bool:
    """Whether a tuple source holds an element the slot owns only as a
    pointer: a by-value tuple cannot take it as it renders."""
    return bool(_owned_by_pointer(s, src_t, slot))


def _existing_object(s: 'Source | None', *, moved: bool = False) -> bool:
    """Whether a slot's own construction from `s` copies an existing
    object, which it must leave as it is: only a fresh value, one dying
    with its statement (`temporary`) or one the caller moves out (`moved`:
    its last use, an implicit-move `return`) hands its object over. A read
    whose provenance nothing states is an existing object."""
    return not moved and (s is None or (s.temporary is not True
                                        and s.held is not Held.FRESH))


# --- tuples, element by element ----------------------------------------------

class TupleTake(Enum):
    """What a tuple conversion takes out of its source's elements."""
    # Each element is copied -- a temporary's inline element excepted:
    # nothing reads the temporary after its conversion, so it moves.
    COPY = auto()
    # The tuple moves: each inline element moves, a pointee is copied (the
    # tuple owns only what it holds inline).
    MOVE_WHOLE = auto()
    # Each element as its own read verdict says (`Source.movable`).
    PER_ELEMENT = auto()


def layout_tuple(expr: THIRExpr) -> 'TupleType | None':
    """The source tuple as declared, `Own` elements kept (the analyzed or
    named type), falling back to the lowered type."""
    lowered = bare_tuple(expr.result_type)
    s = expr.source
    if lowered is None:
        return None
    for t in ((s.analyzed_type, s.named_type) if s is not None else ()):
        bt = bare_tuple(t)
        if (bt is not None
                and len(bt.element_types) == len(lowered.element_types)):
            return bt
    return lowered


def _elem_kind(t: TpyType) -> str:
    """The family a tuple element's two forms differ in: a record /
    container (`T*` vs `T`), a pointer-repr Optional (`T*` vs
    `std::optional<T>`), a pointer-variant union, an open `T`, a nested
    tuple, or a value (one form)."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(unwrap_own(
        unwrap_readonly(t)))))
    if isinstance(t, TypeParamRef):
        return "trait"
    if isinstance(t, TupleType):
        return "tuple"
    if isinstance(t, OptionalType):
        return "optional" if t.uses_pointer_repr() else "value"
    if isinstance(t, UnionType):
        return "union" if union_borrow_form(t) is not None else "value"
    if not t.is_value_type():
        return "record"
    return "value"


def _src_borrows(el: Source) -> bool:
    """The element is held in its borrow form: a bare pointer, an open
    `T`'s `val_or_ptr_t`, a pointer variant / borrow-form nested tuple."""
    return el.pointer_held or el.trait is not None or el.held is Held.BORROWED


def _slot_borrows(es: Slot) -> bool:
    return es.holds in (SlotHolds.BORROWS, SlotHolds.POINTER, SlotHolds.TRAIT)


def _forms_differ(elems: 'tuple[Source, ...]', layout: TupleType,
                  slot: Slot, types) -> bool:
    """Whether any element of a source holding `elems` is held in another
    form than the slot holds it (nested tuples compared element-wise)."""
    for el, et, es in zip(elems, layout.element_types, slot.elems):
        if es.carries_landing():
            # A value element sema landed in a union member is converted
            # into it, as the scalar at that slot is.
            return True
        kind = _elem_kind(et)
        if kind == "value":
            continue
        if kind == "tuple":
            sub = bare_tuple(et)
            if (sub is not None and es.elems is not None
                    and len(es.elems) == len(sub.element_types)
                    and _forms_differ(tuple_elems(el, sub), sub, es, types)):
                return True
            continue
        if _src_borrows(el) != _slot_borrows(es):
            return True
        if kind == "record" and _elem_upcasts(et, es.type, types):
            # A subclass element hands over its base part on its own
            # (`as_base`); the whole tuple's construction would build the
            # base from the subclass object.
            return True
    return False


def _elem_upcasts(et: TpyType, slot_t: TpyType, types) -> bool:
    src = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(unwrap_own(et))))
    st = unwrap_readonly(unwrap_ref_type(unwrap_own(slot_t)))
    base = _upcast_to(src, st, types)
    return base is not None and not _same_type(src, base, types)


def tuple_forms_differ(expr: THIRExpr, slot: Slot, types) -> bool:
    """Whether a tuple source reaches `slot` only element by element."""
    layout = layout_tuple(expr)
    if (layout is None or slot.elems is None or expr.source is None
            or len(slot.elems) != len(layout.element_types)):
        return False
    return _forms_differ(tuple_elems(expr.source, layout), layout, slot,
                         types)


@dataclass
class ElemRead:
    """Reads of one element of a tuple source: `plain` as held, `object`
    through its pointer, `trait_ref` an open `T` element as a usable
    value or reference (`tuple_elem_ref`).

    The read's own facts follow from the element's and the receiver's: an
    element of a receiver that outlives the statement (a place, an unpack's
    holder, a loop's step) lives as long -- a pointer element's pointee is
    storage elsewhere, durable while the pointer is -- and a move of an
    element whose move is its copy (a scalar) is no move."""
    receiver: THIRExpr
    index: int
    type: TpyType
    source: Source
    loc: object
    # The receiver is an iterator's step, which holds a lent reference
    # element as a pointer (a generator's borrow form), a reference (a
    # runtime combinator's `range_elem`) or a `val_or_ref<T>` (a generic
    # producer's): its object reads through `unwrap_ref(tuple_elem_ref)`,
    # which takes each.
    step: bool = False

    def _read(self, *, deref: bool = False, elem_ref: bool = False
              ) -> THIRExpr:
        if deref and self.step and not isinstance(
                unwrap_readonly(self.type), OptionalType):
            deref, elem_ref = False, True
            via_ref = True
        else:
            via_ref = False
        elem_pointer = self.source.pointer_held and not via_ref
        node = THIRSubscript(
            result_type=self.type, receiver=self.receiver,
            index=THIRLiteral(result_type=INT32, value=self.index,
                              loc=self.loc),
            tuple_index=self.index,
            form=_subscript_result_form(self.type, elem_pointer),
            elem_ref=elem_ref, deref=deref, elem_pointer=elem_pointer,
            step_elem=via_ref, loc=self.loc)
        # The read is a subscript of the receiver, no name's: an element a
        # literal was built from (a fresh object, a plain value) is the
        # receiver's storage now.
        rs = self.receiver.source
        # An element of a place is a place: reading it again runs nothing.
        src = replace(self.source, binding=None, id_read=False,
                      place=rs is not None and rs.place,
                      held=(Held.STORAGE
                            if self.source.held in (Held.FRESH, Held.VALUE)
                            else self.source.held))
        if deref or via_ref:
            src = replace(src, held=Held.BORROWED, pointer_held=False)
        if src.temporary is True and (
                src.prvalue or _elem_kind(self.type) != "record"):
            # The conversion's holder keeps a temporary's element to the
            # end of the full expression, an lvalue a slot may point into
            # until then -- except a record element of a temporary the
            # program did not build in place: nothing proves its borrow
            # done by then (BUGS.md#tuple-lend-from-temporary-refused).
            src = replace(src, temporary=False)
        src = replace(src, prvalue=False)
        if (src.temporary is None and rs is not None
                and rs.temporary is False and rs.held in _DURABLE_HELD):
            src = replace(src, temporary=False)
        if src.movable and unwrap_readonly(self.type).copy_is_cheap():
            src = replace(src, movable=False)
        object.__setattr__(node, "source", src)
        node._restamp_reads()
        return node

    def plain(self) -> THIRExpr:
        return self._read()

    def object(self) -> THIRExpr:
        """The element's object: a pointer element dereferenced -- not a
        pointer-repr Optional's, which is that Optional's borrow form."""
        return self._read(deref=self.source.pointer_held and not isinstance(
            unwrap_readonly(self.type), OptionalType))

    def trait_ref(self) -> THIRExpr:
        return self._read(elem_ref=True)

    def at(self, slot: Slot) -> THIRExpr:
        """The element as `slot` reads it: a pointer slot the element as
        held (a pointer passes, an inline element is addressed), an open
        `T` element through its trait -- as held where the slot spells it
        through that trait, or where the read moves it (its storage
        conversion copies a pointee) --, any other slot the element's object
        (a pointer element dereferenced)."""
        if slot.holds is SlotHolds.POINTER and not (
                self.step and self.source.pointer_held
                and not isinstance(unwrap_readonly(self.type),
                                   OptionalType)):
            return self.plain()
        if self.source.trait is not None:
            if slot.trait is self.source.trait or self.source.movable:
                return self.plain()
            return self.trait_ref()
        return self.object()


def _elem_takes(el: Source, take: TupleTake, dead: bool) -> bool:
    """Whether a conversion moves element `el` out of its source: an
    element held inline, or through an open `T`'s trait (whose storage
    conversion still copies a pointee) -- never a bare pointer's pointee
    unless its read verdict moves it."""
    if take is TupleTake.PER_ELEMENT:
        return el.movable
    inline = not el.pointer_held
    if take is TupleTake.MOVE_WHOLE:
        return inline
    return dead and inline


@dataclass(frozen=True)
class Built:
    """A tuple built element by element, and each leaf one of its owned
    elements copies out of existing storage (`Plan.copied`)."""
    expr: THIRExpr
    copied: tuple[tuple[ElemPath, TpyType], ...] = ()


def upcast_base(expr: THIRExpr, member: TpyType,
                types) -> 'TpyType | None':
    """The record of `member` a subclass object `expr` lands in, None for a
    source of the member's own class (or no record)."""
    s = expr.source
    if s is None or s.pointer_held or expr.result_type is None:
        return None
    return _upcast_to(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(
        expr.result_type))), member, types)


def _upcast_to(src_t: TpyType, member: TpyType, types) -> 'TpyType | None':
    """The record of `member` an object of record `src_t`, a subclass of
    it, lands in; None for no subclass upcast."""
    base = absorbed_member(member, src_t, types)
    return base if _record_slice_upcast_ok(src_t, base, types) else None


def as_base(expr: THIRExpr, member: TpyType, types, *,
            moved: bool = False) -> 'THIRExpr | None':
    """`expr` built into storage of the record `member`: an object of a
    subclass hands over its base part -- an existing object copied
    (`static_cast<const B&>(x)`), a moved one or a fresh value moved
    (`static_cast<B&&>(std::move(x))`, `static_cast<B&&>(Sub(..))`). Built
    from the subclass itself, the base would run a user `__init__` taking
    the subclass where CPython keeps the object's value. `moved`: the
    conversion moves `expr` out of its storage. None for a source of the
    member's own class (`upcast_base`)."""
    base = upcast_base(expr, member, types)
    if base is None:
        return None
    rvalue = not _existing_object(expr.source, moved=moved)
    return THIRFormConvert(result_type=base,
                           value=expr.moved() if moved else expr,
                           form=Form.STORAGE, materialize=False,
                           base_copy=True, move=rvalue, loc=expr.loc)


def _build_tuple(receiver: THIRExpr, layout: TupleType,
                 elems: 'tuple[Source, ...]', slot: Slot, types, *,
                 take: TupleTake, dead: bool) -> 'Built | Refuse':
    st = storage_type(_slot_tuple(slot.declared or slot.type))
    out: list[THIRExpr] = []
    copied: list[tuple[ElemPath, TpyType]] = []
    for i, (el, et, es) in enumerate(zip(elems, layout.element_types,
                                         slot.elems)):
        # An element read has no source location of its own: it is the
        # conversion's, not a subscript the program wrote. What the
        # conversion takes out of the source is the element's move.
        r = ElemRead(receiver, i, storage_type(et),
                     replace(el, movable=_elem_takes(el, take, dead)), None)
        read = r.at(es)
        plan = _convert(read, es, types)
        if isinstance(plan, Refuse):
            if plan.key == "borrow_source" and read.source.temporary is True:
                # BUGS.md#tuple-lend-from-temporary-refused
                return Refuse("lend_from_temporary", message=(
                    "a tuple element borrowed from a temporary value is not "
                    "supported; bind the value to a variable first"))
            return plan
        out.append(plan.expr)
        copied.extend(((i,) + p, t) for p, t in plan.copied)
    spelled = (_slot_tuple(slot.declared)
               if slot.elements_by_result else None)
    return Built(THIRTupleLiteral(
        result_type=st, elements=tuple(out), spelled=spelled,
        spelled_const=slot.const and spelled is not None,
        loc=receiver.loc), tuple(copied))


def _slot_tuple(t: 'TpyType | None') -> 'TupleType | None':
    """The tuple a slot declares, an Optional's payload's."""
    bare = peel_slot(t) if t is not None else None
    return bare_tuple(bare.inner if isinstance(bare, OptionalType) else bare)


def per_element(expr: THIRExpr, slot: Slot, types, *,
                take: TupleTake) -> 'Built | Refuse':
    """THE tuple conversion: a source held in another form than `slot`
    holds its tuple, built as `THIRTupleLiteral` over each element read
    (`THIRSubscript`) converted as its scalar is at that element's slot.
    A source that is no place is evaluated once, bound by the literal's
    own lambda (`THIRTupleLiteral.bound`); a prvalue is a value nothing
    reads after the conversion, an lvalue is read through by reference.
    `take` says what moves out of it."""
    layout = layout_tuple(expr)
    s = expr.source
    if layout is None or s is None or slot.elems is None or len(
            slot.elems) != len(layout.element_types):
        return Refuse("tuple_source")
    bound = None
    dead = False
    receiver = expr
    if not s.place:
        bound = expr
        dead = s.prvalue
        read_source = (replace(s, temporary=True, movable=False,
                               binding=None, id_read=False)
                       if dead else s)
        receiver = THIRTempRead(result_type=expr.result_type,
                                read_id=BOUND_SOURCE_READ,
                                source=read_source, loc=expr.loc)
    elems = tuple_elems(s, layout, dead=dead)
    built = _build_tuple(receiver, layout, elems, slot, types, take=take,
                         dead=dead)
    if bound is None or isinstance(built, Refuse):
        return built
    return replace(built, expr=replace(built.expr, bound=bound))


def _to_borrow_tuple(expr: THIRExpr, s: Source, slot: Slot, types, *,
                     movable: bool, implicit: bool,
                     explicit_copy: bool) -> Plan | Refuse:
    """A result tuple in borrow form (`std::tuple<.., T*>`), element by
    element: a slot element that hands back a borrow takes a pointer, one
    the result owns takes the value. A source already holding each element
    so passes; any other is built element by element (`per_element`): an
    element the result borrows that the source holds inline (a storage
    tuple lvalue) is pointed into, one the result owns that the source
    holds as a pointer has its pointee copied in. The owned elements take
    the storage rows' rules: a movable source moves them (spelled where
    the slot does not move implicitly), any other copy of an object is one
    sema declared. A tuple that dies with the statement has nothing to
    point into."""
    tt = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(slot.declared)))
    src_t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(
        expr.result_type)))
    if isinstance(tt, OptionalType):
        # A nullable result: the whole optional of that very layout passes;
        # a tuple lands in its payload, which the optional absorbs.
        if isinstance(src_t, OptionalType):
            # A binding or a call holding the result's own layout; a
            # member's storage optional holds its elements inline.
            return (Plan(expr, Effect.PASS)
                    if s.id_read or s.held is not Held.STORAGE
                    else Refuse("borrow_source"))
        tt = unwrap_readonly(tt.inner)
    if not isinstance(tt, TupleType) or not isinstance(src_t, TupleType):
        return Refuse("borrow_source")
    src_ptr = _elems_by_pointer(s, src_t)
    want_ptr = [e.holds in (SlotHolds.BORROWS, SlotHolds.POINTER)
                for e in slot.elems]
    lift = any(w and not p for w, p in zip(want_ptr, src_ptr))
    own = any(e.holds is SlotHolds.OWNS and p
              for e, p in zip(slot.elems, src_ptr))
    owned = tuple(leaf for i, e in enumerate(slot.elems)
                  if e.holds is SlotHolds.OWNS and is_reference_leaf(e.type)
                  for leaf in leaves_at(e.type, (i,)))
    owns_object = bool(owned)
    mv = owns_object and tuple_moves(expr, explicit_copy=explicit_copy,
                                     movable=movable)
    if lift and own:
        return Refuse("borrow_source")
    if own:
        if mv:
            per_elem = elementwise_plan(expr, slot, types)
            if per_elem is not None:
                return per_elem
        # Each owned element the source holds by pointer is copied in.
        built = per_element(expr, slot, types, take=TupleTake.COPY)
        if isinstance(built, Refuse):
            return built
        return Plan(built.expr, Effect.COPY, copied=built.copied)
    if not lift and tuple_forms_differ(expr, slot, types):
        # No element the result owns or borrows is a pointer of the other
        # kind, but a union, open `T` or nested element is held in another
        # form (a lend out of it checks its own lifetime).
        built = per_element(expr, slot, types, take=TupleTake.COPY)
        if isinstance(built, Refuse):
            return built
        return Plan(built.expr, Effect.LIFT, copied=built.copied)
    if not lift:
        if owns_object and not mv and implicit and not s.captured:
            # The result's own `return` would move the id-expression sema
            # declared a copy of; the borrow form has no spelled copy.
            return Refuse("tuple_source")
        if mv and not implicit:
            return Plan(THIRMove(result_type=expr.result_type, value=expr,
                                 form=expr.form, loc=expr.loc), Effect.MOVE)
        if owns_object and slot.construct is SlotConstruct.PASS and (
                _existing_object(s, moved=mv)):
            # A parameter only refers to its argument, so the copy of what
            # the slot owns is made here.
            built = per_element(expr, slot, types, take=TupleTake.COPY)
            if isinstance(built, Refuse):
                return built
            return Plan(built.expr, Effect.COPY, copied=built.copied)
        # The result's own construction copies each element it owns.
        return Plan(expr, Effect.PASS,
                    copied=(owned if _existing_object(s, moved=mv)
                            else ()))
    if s.temporary is False and s.held not in _DURABLE_HELD:
        # Nothing outlives a source held in no storage; a temporary's lend
        # is refused per element (`_lendable` at each element's slot).
        return Refuse("borrow_source")
    # Each element the result borrows points into the source; each it owns
    # moves out where the read moves it, else is the copy its own read
    # record declares (sema warned it) or none.
    built = per_element(expr, slot, types,
                        take=TupleTake.PER_ELEMENT if mv else TupleTake.COPY)
    if isinstance(built, Refuse):
        return built
    bound = built.expr.bound
    if slot.retained and bound is not None and s.prvalue:
        # A fresh source its statement keeps is held there, the elements
        # pointing into the held tuple.
        return Plan(built.expr, Effect.MATERIALIZE, copied=built.copied,
                    storage_request=StorageRequest(
                        storage_type(bound.result_type), held=bound))
    return Plan(built.expr, Effect.COPY if built.copied else Effect.LIFT,
                copied=built.copied)


def _lift_renders(member_t: TpyType, rt: 'TpyType | None',
                  pointer_held: bool, types) -> bool:
    """Whether the borrow->storage conversion has a render for this
    (source, member) pair: the pointer-repr Optional and pointer-variant
    lifts over a source of that very type, the tuple lift likewise, the
    view->owned copy, the open-`T` construction, and a record / container
    member off a reference (never a raw pointer) it absorbs."""
    if isinstance(member_t, OptionalType):
        return rt == member_t and (member_t.uses_pointer_repr()
                                   or member_t.uses_generic_param_trait())
    if isinstance(member_t, UnionType):
        return rt == member_t and _eligible_ptr_union(member_t,
                                                      types) is not None
    if isinstance(member_t, TupleType):
        return (isinstance(rt, TupleType) and tuple_stores_into(rt, member_t)
                and (_f1_tuple(member_t, types) is not None
                     or _nested_storage_tuple(member_t, types) is not None))
    if (_resolved_str_value(member_t, types) is not None
            or _resolved_bytes_value(member_t, types) is not None):
        # The view->owned copy; a view member has no storage form to lift to.
        return (rt is not None and not holds_borrowing_view(member_t)
                and _same_viewfam(rt, member_t, types))
    if isinstance(member_t, TypeParamRef):
        return True
    return (record_like(member_t, types) and _absorbs(member_t, rt, types)
            and not pointer_held)


def _view_copied_owner(t: TpyType, construct: SlotConstruct,
                       types) -> 'TpyType | None':
    """The owned type a VALUE slot holds when its construction takes no
    implicit conversion from its own view: a copy-initialized result,
    parameter or declaration takes none from any owned buffer passed as a
    view (the view constructor is explicit), an assignment none where
    `TypeDef.owned_from_view_explicit`."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    t = _resolve_pending_view(t, types) or t
    if construct in (SlotConstruct.RETURN, SlotConstruct.PASS,
                     SlotConstruct.COPY_INIT):
        # Copy-initialized, as a parameter is.
        return t if has_view_param_form(t) else None
    return t if owned_from_view_explicit(t) else None


def view_to_owned(expr: THIRExpr, slot: Slot, types) -> 'Plan | None':
    """A view source at a value slot holding an owned buffer whose
    construction takes no implicit conversion from its view
    (`_view_copied_owner`): the spelled copy (`std::string(v)`); at a
    deduced destination a bare string literal too."""
    if (slot.holds is not SlotHolds.VALUE
            or slot.representation is Representation.VIEW):
        # A view slot holds the view itself: nothing is owned.
        return None
    # A deduced destination takes the argument's own type: nothing converts
    # the view at its construction, as at a copy-initialized parameter --
    # nor a bare string literal, whose `const char[N]` would be the type.
    deduced = slot.materializer is Materializer.DEDUCED
    construct = SlotConstruct.PASS if deduced else slot.construct
    owner_t = _view_copied_owner(slot.type, construct, types)
    if owner_t is None or not (expr.source.held is Held.BORROWED
                               or (deduced and expr.form is Form.VALUE)):
        return None
    return Plan(THIRFormConvert(result_type=owner_t, value=expr,
                                form=Form.STORAGE, move=False, loc=expr.loc),
                Effect.COPY)


def _open_param_read(s: Source) -> bool:
    """A read held in its open-`T` parameter form (`Source.open_t_form`)."""
    return s.open_t_form


def is_open_t_binding(s: Source) -> bool:
    """Whether NAME read `s` reads a binding held in an open-`T` parameter
    form -- an open-result local, or a parameter declared a bare open `T`:
    `stamp_source`'s one decision of `Source.open_t_binding`."""
    if s.open_result:
        return True
    pt = s.param_type
    return pt is not None and open_type_param(pt) is not None


def open_t_convert(expr: THIRExpr, t: TpyType, sink: OpenTSink
                   ) -> THIRFormConvert:
    """`expr` converted to the open-`T` storage `t` that `sink` builds."""
    return THIRFormConvert(result_type=t, value=expr, form=Form.STORAGE,
                           open_t_sink=sink, loc=expr.loc)


def open_param_convert(expr: THIRExpr, t: TpyType, sink: OpenTSink
                       ) -> 'THIRFormConvert | None':
    """The bare read of an open-`T` PARAM, held in its parameter form,
    converted to the `t` storage `sink` builds (`param_to_storage<T>`,
    `param_to_return<T>`, `param_to_assign<T>`); None for any other read.
    The one construction every open-`T` sink of a PARAMETER read takes (a
    borrow of an existing `T`, a loop variable, takes `open_t_convert`
    directly); a node with no source (a literal) is no such read."""
    if expr.source is None or not _open_param_read(expr.source):
        return None
    ot = expr.source.open_type
    held = (unwrap_readonly(unwrap_ref_type(ot)) if isinstance(ot, TpyType)
            else None)
    if isinstance(held, UnownedParam):
        # A local of the storage form (a nested call's `storage_t<T>`
        # result) owns nothing more at `T = Own[X]`: its own form decides.
        t = held
    return replace(open_t_convert(expr, t, sink),
                   open_t_last=expr.source.open_last,
                   open_slot_last=expr.source.slot_last)


def open_trait_lift(expr: THIRExpr, t: TpyType, trait: TraitAbi, *,
                    is_const: bool = False) -> THIRFormConvert:
    """An open `T` lent into a slot that spells it through its trait (a
    tuple element's `val_or_ptr_t<T>`, a `T | None` parameter's
    `opt_val_or_ptr_t<T>`), carrying the read's last use: where the slot holds
    the value (`T = Own[X]`, a value storage type) that read hands it
    over, as the twin's `std::move(x)` does."""
    s = expr.source
    return THIRFormConvert(
        result_type=t, value=expr, form=Form.BORROW, is_const=is_const,
        trait=trait,
        open_t_last=(s is not None and s.open_last and _open_param_read(s)),
        open_slot_last=s is not None and s.slot_last, loc=expr.loc)


def moves_implicitly(slot: Slot, s: Source, *,
                     open_local: bool = False) -> bool:
    """A result's own `return` moves an id-expression naming an object of
    the returning body implicitly (C++'s `return x;`); a capture is the
    enclosing body's. `open_local`: the read is an open-result local at its
    last use, read through its pointer (`(*acc)`, no id-expression), which
    the twin's `return acc;` names itself."""
    return (slot.implicit_move and (s.id_read or open_local)
            and not s.captured)


def return_moves(slot: Slot, expr: THIRExpr) -> bool:
    """The result's own `return` moves the object `expr` names: an
    id-expression naming an object the returning body owns -- a binding
    owning what it holds, even where a row keeps its other reads from
    moving (a value type's) -- that sema declared no copy of. A narrowed
    read names the member's alias, a reference no `return` moves."""
    s, under = expr.source, expr.uncoerced.source
    return (s is not None and under is not None and moves_implicitly(slot, s)
            and not under.must_copy and not under.narrowed
            and (under.movable or under.owns_object))


def _direct_return_handoff(node: 'THIRFormConvert | None', expr: THIRExpr,
                           slot: Slot) -> 'THIRFormConvert | None':
    """A parameter's or an open-result local's last use at the C++
    `return x;` itself: the twin's by-value parameter or local moves there
    implicitly (into `T`, `Own[T]` or a value `T | None` alike). A staged or
    frame-field return copies."""
    if node is not None and (node.open_t_last or node.open_slot_last) and (
            moves_implicitly(slot, expr.source,
                             open_local=node.open_slot_last)):
        return replace(node, open_t_handoff=True)
    return node


def open_param_result(expr: THIRExpr, slot: Slot,
                      member: 'TpyType | None' = None, *,
                      sink: OpenTSink = OpenTSink.STORAGE
                      ) -> 'Plan | None':
    """A result handed the bare read of an open-`T` PARAM, held in its
    parameter form (`param_val_or_ref_t<T>`, a view at a view-family
    instantiation) whatever `T`'s bound: an open-`T` result
    (`val_or_ref_t<T>`) takes `param_to_return<T>`, which owns at a
    value-typed `T` and passes a reference-typed one through; an open-`T`
    member of a storage result (`T | None` as `std::optional<T>`) builds
    its storage form, `param_to_storage<T>` -- or, at the `sink` of an
    assignment, hands the read to it (`param_to_assign<T>`). Only a bare
    open-`T` param (not `Own[T]`) is that read."""
    if (expr.source is not None and expr.source.open_result
            and expr.source.id_read
            and slot.construct is SlotConstruct.RETURN
            and slot.trait is not TraitAbi.OPT_VAL_OR_PTR):
        # A `val_or_ref_t<T>` local is the result's own form: the
        # id-expression returns it (moved where it owns).
        return None
    if slot.holds is SlotHolds.TRAIT:
        if (slot.trait in (TraitAbi.YIELD_SLOT, TraitAbi.VAL_OR_PTR)
                or slot.construct is SlotConstruct.PASS):
            return None
        if slot.trait is TraitAbi.OPT_VAL_OR_PTR:
            # A `T | None` result or local holds the value at a value `T`
            # and the address at a reference one; a direct `return x;`
            # hands a by-value parameter over, as the twin's does.
            if expr.source is None or not _open_param_read(expr.source):
                return None
            node = _direct_return_handoff(
                open_trait_lift(expr, slot.type, TraitAbi.OPT_VAL_OR_PTR,
                                is_const=slot.const),
                expr, slot)
            return Plan(node, Effect.LIFT, row="open_tparam_param")
        node = _direct_return_handoff(
            open_param_convert(expr, slot.type, OpenTSink.RETURN), expr, slot)
        return (Plan(node, Effect.LIFT, row="open_tparam_param")
                if node is not None else None)
    if isinstance(member, TypeParamRef):
        node = _direct_return_handoff(
            open_param_convert(expr, member, sink), expr, slot)
        return (Plan(node, Effect.COPY, copied=tuple(leaves_at(member, ())))
                if node is not None else None)
    return None


def _trait_form_read(s: Source, expr: THIRExpr) -> bool:
    """A read already held in the generic `T | None` trait form: a
    parameter or a trait local named whole (a local holding a storage
    Optional is STORAGE), or a call handing one back."""
    if s.prvalue:
        return generic_opt_trait_type(expr.result_type) is not None
    return (s.id_read and not expr.reads_unwrapped
            and s.held is not Held.STORAGE
            and generic_opt_trait_type(s.named_type) is not None)


def _trait_const_read(s: Source, expr: THIRExpr) -> bool:
    """Whether trait-form read `expr` (`_trait_form_read`) is the const
    form (`opt_val_or_cptr_t<T>`): a const binding, or a `readonly[T] |
    None` -- a call handing one back, or a binding of that type."""
    b = s.binding
    # A resumable frame's member is mutable unless the frame holds it const.
    if (b.frame_const if b is not None and b.frame_class is not None
            else s.const):
        return True
    opt = generic_opt_trait_type(expr.result_type if s.prvalue
                                 else s.named_type)
    return opt is not None and readonly_access(opt.inner)


def trait_none(slot_t: 'TpyType | None', *, const: bool = False,
               targ_cpp: 'str | None' = None,
               result_type: 'TpyType | None' = None,
               storage: bool = False,
               slot_cpp: 'str | None' = None,
               at_slot: bool = False,
               loc=None) -> 'THIRExpr | None':
    """None at a slot whose C++ type depends on a type parameter
    (`open_none_type`: a generic `T | None`, an owned one): the one producer
    of an open slot's None. A storage slot (`storage`: a field, an element,
    a yielded value, a local held as its storage) and an owned one are
    `std::optional<storage_t<T>>` at every `T`, so their None is the literal
    `std::nullopt`, which disengages the slot in place. Any other slot's
    form varies with `T`, and its None is `::tpy::none_of<Slot>()`, a value
    of the slot's own type at whichever form the instantiation picks.
    `Slot` is the slot's declared C++ type: `slot_cpp` where the caller
    holds what its declaration renders (`frame_capture.param_type_cpp`,
    `typesys.result_decl`); else the trait form (`opt_val_or_ptr_t<T>`,
    const where the slot is; at a call's parameter, at `targ_cpp`, the
    template argument that call emits for `T`); with `at_slot`, no type at
    all: the None of whichever slot it lands in, typed by its printer (a
    declaration's default). `result_type`: at a call's parameter, the
    parameter as that call instantiates it. None for any other slot type."""
    opt = open_none_type(slot_t)
    if opt is None:
        return None
    if storage or generic_opt_trait_type(slot_t) is None:
        return THIRLiteral(result_type=result_type or slot_t, value=None,
                           form=Form.STORAGE, loc=loc)
    cpp = (None if at_slot
           else slot_cpp if slot_cpp is not None
           else generic_opt_trait_cpp(slot_t, const, targ_cpp))
    return THIRDefaultConstruct(result_type=result_type or opt,
                                cpp_type=cpp, none=True, form=Form.VALUE,
                                loc=loc)


def none_at(slot_t: TpyType, *, slot_cpp: 'str | None' = None,
            loc=None) -> THIRExpr:
    """None at a slot of type `slot_t`: a slot declared `slot_cpp` (a
    parameter, `frame_capture.param_type_cpp`) takes the open slot's None
    built at that type; any other -- a field, an element, a local, an
    argument held as its storage -- its storage None (`trait_none`), else
    the None literal the slot's own repr spells (`std::nullopt`, a union's
    None member)."""
    return (trait_none(slot_t, storage=slot_cpp is None, slot_cpp=slot_cpp,
                       loc=loc)
            or THIRLiteral(result_type=slot_t, value=None,
                           form=Form.STORAGE, loc=loc))


def slot_none(slot: 'Slot', *, loc=None) -> 'THIRExpr | None':
    """None a statement writes to value slot `slot` -- a `return`'s, a
    `yield`'s, an async payload's destination -- holding an open
    `T | None`: at the C++ type its builder recorded from the declaration
    (`Slot.decl_cpp`, `typesys.result_decl`), else at the form it holds --
    the trait form for a TRAIT slot, const where it is, its storage
    otherwise; a storage slot (`Slot.none_in_place`) disengages in place.
    None at a borrow slot or another type."""
    if slot.holds in (SlotHolds.POINTER, SlotHolds.BORROWS):
        return None
    return trait_none(slot.type, const=slot.const, slot_cpp=slot.decl_cpp,
                      storage=((slot.decl_cpp is None or slot.none_in_place)
                               and slot.holds is not SlotHolds.TRAIT),
                      loc=loc)


# --- the union member a value lands in ----------------------------------------



def check_unlanded(union: TpyType, src: 'TpyType | None', loc,
                   verb: str = "converted into") -> None:
    """A `src` value reaching `union` with no member recorded at its
    boundary: none is recorded only where the union is decided per
    instantiation (`landing_exempt`); anywhere else its absence is an
    internal error -- no code after sema chooses a member."""
    if not landing_exempt(union, src):
        raise internal_error(
            "union.no_landing",
            f"a {src} value {verb} {union} with no union member recorded "
            f"at its boundary", loc)


# --- the whole-union classifier ------------------------------------------------
# Whether a value reaching a union slot is the whole union or a value of one
# of its members, asked once: before lowering over the source's declared and
# analyzed types (`landing`), after it over the rendered value
# (`_whole_union_source`).

def _slot_union(t: 'TpyType | None') -> 'TpyType | None':
    """The union a storage slot of type `t` builds a non-union value into:
    the slot's own, or an Optional's payload union. A recursive alias's
    wrapper builds its variant from the alternative it is handed, so the
    value lands in a member there too."""
    t = unwrap_readonly(t) if t is not None else None
    if isinstance(t, OptionalType):
        t = unwrap_readonly(t.inner)
    return t if t is not None and union_members(t) is not None else None


def _union_like(t: 'TpyType | None') -> bool:
    """A type whose values are a union's (a recursive alias's placeholder
    names its union; absence and an Optional are one)."""
    t = unwrap_readonly(t) if t is not None else None
    return isinstance(t, (UnionType, OptionalType, NoneType,
                          RecursiveAliasInstanceType, AliasRef))


def whole_union(t: 'TpyType | None', union: 'TpyType | None', *,
                spells_literal: bool = False,
                named: 'TpyType | None' = None) -> bool:
    """A value of type `t` reaching a slot of union `union` is a whole
    union, not a value of one of its members: absence, a union value (a
    fresh union a call hands back) that is no alternative of the slot's
    union -- an alternative that is a union of its own (`Tree[int32 |
    str]`'s `int32 | str`) is a member value -- or a narrowed read of
    storage declared (`named`) as the whole union, which is copied as it
    is, holding the member it holds. A literal is the value it spells,
    whatever slot type it was lowered against; a narrowed Optional's
    payload is a member value like any other."""
    bare = _bare(t)
    if bare is None:
        return True
    if not spells_literal and _union_like(bare) and (
            isinstance(unwrap_readonly(bare), NoneType) or union is None
            or unwrap_readonly(bare) not in _slot_members(union)):
        return True
    return _names_whole(named, union)


def _names_whole(named: 'TpyType | None', slot_t: 'TpyType | None') -> bool:
    """The storage a source names is declared (`named`) as the whole of
    the union or Optional slot type `slot_t`: its read is that whole value,
    whatever member it holds."""
    return named is not None and slot_t is not None and _bare(named) == slot_t


def _whole_union_source(expr: THIRExpr, union: TpyType) -> bool:
    """`whole_union` over a lowered source: its value under any
    passthrough coercion, with what it renders and the storage it names."""
    under = expr.uncoerced
    return whole_union(
        under.result_type, union, spells_literal=under.spells_literal,
        named=under.source.named_type if under.source is not None else None)


def _bare(t: 'TpyType | None') -> 'TpyType | None':
    return storage_type(t) if t is not None else None


def _member_value(v: THIRExpr, member: TpyType, types,
                  result_type: 'TpyType | None' = None, *,
                  in_place: bool = False, whole: 'str | None' = None,
                  implicit_move: bool = False) -> THIRExpr:
    """THE union step: `v`, a value of union member `member`, as the
    union's construction takes it, the result carrying the member.

    It passes through where it renders as the member already or converts to
    it the way the alternative's own construction would (a subclass's base
    part, a covariant wrapper, a structural protocol's conforming value); an
    int literal is respelled at the member's exact width. A value-type
    object a mutable lvalue names is handed over as the const lvalue its
    copy takes: the alternative is direct-initialized from it, which would
    prefer a forwarding constructor template (a protocol parameter's) over
    the copy. Any other value -- a view of an owned buffer member included,
    whose construction is explicit -- is converted to the alternative
    explicitly (typed `result_type`, the member by default).

    `implicit_move`: `v` is the name a `return` moves implicitly, handed
    over as it is, or moved explicitly where the construction makes it an
    operand.

    Where the union is spelled around the value (`in_place`: a parameter's
    temporary of the full expression, an overload pin), that explicit
    construction is the union's own in-place one, handed the member's
    constructor arguments (`std::in_place_type<M>, v`), so no member
    temporary is built and moved. `whole` spells the union here (an
    overload pin's value-union parameter)."""
    value = _member_part(v, unwrap_readonly(member), types, result_type,
                         in_place=((in_place or whole is not None)
                                   and _builds_in_place(result_type)),
                         implicit_move=implicit_move)
    if whole is None:
        return value
    return THIRCoerce(result_type=result_type or value.result_type,
                      expr=value, coercion_name=UNION_MEMBER_COERCION,
                      wrap=f"{whole}({{0}})", member=unwrap_readonly(member),
                      loc=v.loc)


def _builds_in_place(t: 'TpyType | None') -> bool:
    """A union of type `t` spelled around a member value takes the
    member's constructor arguments in place (`std::in_place_type<M>`): a
    recursive alias's wrapper has one forwarding constructor and an
    Optional's payload union is built by the Optional, so both take the
    member value as their one argument."""
    t = unwrap_readonly(t) if t is not None else None
    if t is None or isinstance(t, OptionalType):
        return False
    union = _slot_union(t)
    return union is not None and not union.needs_wrapper()


def member_int_literal(v: THIRExpr, member: TpyType,
                       types) -> 'THIRExpr | None':
    """Int literal `v` respelled at int member `member`'s exact width, as
    the union step builds it; None for any other value or member."""
    member = unwrap_readonly(member)
    if not (is_fixed_int_type(member) or is_big_int_type(member)):
        return None
    spelled = v.as_member_literal(
        member, lambda value: render_int_literal_value(
            value, member, default_int_type=types.ctx.default_int_type,
            type_to_cpp=lambda t: t.to_cpp(), exact_type=True))
    return _as_member(spelled, member) if spelled is not None else None


def _member_part(v: THIRExpr, member: TpyType, types,
                 result_type: 'TpyType | None', *, in_place: bool,
                 implicit_move: bool) -> THIRExpr:
    """`_member_value`'s value of `member` (bare), unspelled."""
    spelled_literal = member_int_literal(v, member, types)
    if spelled_literal is not None:
        return spelled_literal
    rendered = v.rendered_type
    view = v.unmoved
    if (view.source is not None and view.source.held is Held.BORROWED
            and rendered is not None and has_view_param_form(member)
            and _same_viewfam(rendered, member, types)):
        # A view of an owned buffer member: the buffer's construction from
        # its view is explicit (a view's move hands over the view itself).
        if in_place:
            return _in_place(view, member, result_type)
        return _as_member(THIRFormConvert(
            result_type=member, value=view, form=Form.STORAGE,
            move=False, loc=v.loc), member)
    if (renders_as(rendered, member, types.registry)
            or (is_protocol_type(member) and not is_dyn_protocol(member))
            or (rendered is not None and _covariant_record_upcast_ok(
                unwrap_readonly(rendered), member, types))):
        # A structural protocol member is the conforming value itself: the
        # parameter's type is deduced from it. A covariant wrapper converts
        # as the member's own construction does.
        if (not implicit_move and v.unmoved is v
                and member.is_value_type() and record_like(member, types)
                and _mutable_lvalue(v.source)):
            return THIRCoerce(
                result_type=v.result_type, expr=v,
                coercion_name=UNION_MEMBER_OBJECT_COERCION,
                wrap=f"static_cast<const {member.to_cpp()}&>({{0}})",
                member=member, form=v.form, source=v.source, loc=v.loc)
        return _as_member(v, member)
    # A subclass object hands over its base part, no slice of it built.
    based = as_base(v, member, types)
    if based is not None:
        return _as_member(based, member)
    if implicit_move and v.unmoved is v:
        # The id-expression a `return` would move is an operand now.
        v = v.moved()
    if in_place:
        return _in_place(v, member, result_type)
    return THIRCoerce(result_type=result_type or member, expr=v,
                      coercion_name=UNION_MEMBER_COERCION,
                      wrap=f"static_cast<{member.to_cpp()}>({{0}})",
                      member=member, form=Form.VALUE, loc=v.loc)


def _in_place(v: THIRExpr, member: TpyType,
              result_type: 'TpyType | None') -> THIRExpr:
    """The arguments of a spelled union's in-place construction of
    `member` from `v`: the alternative is built from `v` in place."""
    return THIRCoerce(result_type=result_type or member, expr=v,
                      coercion_name=UNION_MEMBER_COERCION,
                      wrap=f"std::in_place_type<{member.to_cpp()}>, {{0}}",
                      member=member, form=Form.VALUE, loc=v.loc)


def _mutable_lvalue(s: 'Source | None') -> bool:
    """A read naming existing storage the program may still write: no
    value its statement creates, nothing const."""
    return (s is not None and not s.prvalue and s.held is not Held.FRESH
            and s.temporary is not True and not s.const
            and not s.deep_const)


def _as_member(v: THIRExpr, member: TpyType) -> THIRExpr:
    """`v`, already rendered as union member `member`'s own C++ type, under
    an identity conversion carrying the member: the C++ is `v`'s own, and
    what reads the union's construction (MIR) reads the member sema landed
    it in rather than re-finding one from the value's type."""
    return THIRCoerce(result_type=v.result_type, expr=v,
                      coercion_name=UNION_MEMBER_COERCION, member=member,
                      form=v.form, loc=v.loc)


def _coerced_into_member(expr: THIRExpr, union: TpyType) -> bool:
    """`expr` is sema's coercion of a member value (a literal, whatever
    slot type it was lowered against) into `union`: what `land_value`
    lands in the member recorded at its boundary."""
    under = expr.uncoerced
    return under is not expr and not whole_union(
        under.result_type, union, spells_literal=under.spells_literal)


def land_paths(expr: THIRExpr, target: 'TpyType | None',
               members: 'Mapping[ElemPath, TpyType]', types,
               path: ElemPath = ()) -> THIRExpr:
    """`land_value` at every element path of a value a boundary receives:
    a tuple literal's elements each at their own path, at any depth."""
    st = storage_type(target)
    if isinstance(st, TupleType):
        built = expr.with_elements(
            lambda i, el: land_paths(el, st.element_types[i]
                                     if i < len(st.element_types) else None,
                                     members, types, path + (i,)))
        return built if built is not None else expr
    if st is None:
        return expr
    return land_value(expr, st, members.get(path), types)


def land_value(expr: THIRExpr, target: TpyType,
               member: 'TpyType | None', types) -> THIRExpr:
    """A non-union value at a union `target` reached outside `convert`, in
    the member recorded for the value's boundary (the union step,
    `_member_value`; `check_unlanded` where none is)."""
    union = _slot_union(target)
    if union is None:
        return expr
    held = expr.with_held(lambda v: land_value(v, target, member, types))
    if held is not None:
        return held
    if _whole_union_source(expr, union):
        return expr
    if member is None:
        check_unlanded(union, _bare(expr.uncoerced.result_type), expr.loc)
        return expr
    if _union_like(member):
        # A recursive alias's alternative that is a union of its own
        # (`Tree[int32 | float]`): the wrapper's variant builds it from the
        # value, as the alternative's own converting constructor does.
        return _as_member(expr, unwrap_readonly(member))
    coerced = expr.into_member(
        member, lambda inner: _member_value(inner, member, types))
    if coerced is not None:
        return coerced
    return _member_value(expr, member, types, result_type=target)


# --- the slot side of a read --------------------------------------------------

@dataclass(frozen=True)
class Landing:
    """The part of a storage slot a source lands in, decided from the
    source's binding and analyzed type before it is lowered (the read is
    lowered under it) and again after (`convert` reads the same rule)."""
    member: TpyType
    # The storage the source names (a binding, a field) is the slot's own
    # Optional / union: it is read whole and lifts whole, flow narrowing
    # notwithstanding.
    whole_binding: bool
    # The type the source is read as before its conversion: the part it
    # lands in, except a member value at a union slot, read as itself --
    # the member it lands in is `convert`'s to apply.
    read_as: TpyType


def landing(binding: BindingRepr | None, named_t: 'TpyType | None',
            analyzed_t: 'TpyType | None', slot_t: TpyType,
            types, *, unwrapped: bool = False) -> Landing:
    """`named_t`: the declared type of the storage the source names
    (`Source.named_type`). `unwrapped`: the read takes a narrowed
    Optional's payload, not the storage it names. A union slot's member is
    no part decided here: sema recorded it, and `convert` converts the
    value at that member's slot (`_member_plan`)."""
    if unwrapped:
        named_t = None
    member = absorbed_member(slot_t, storage_type(analyzed_t), types)
    whole = (isinstance(slot_t, (OptionalType, UnionType))
             and _names_whole(named_t, slot_t))
    if whole:
        member = slot_t
    elif (binding is not None and binding.type is not None
          and binding.reads_as_pointer and _ptr_opt(slot_t)):
        # A POINTER-bound source is already the borrow form of the
        # pointer-repr Optional slot: it lifts whole, never dereffed.
        member = slot_t
    own = storage_type(analyzed_t)
    # A literal is lowered at the member it lands in.
    read_as = (own if not whole and _slot_union(slot_t) is not None
               and not whole_union(own, _slot_union(slot_t))
               and not isinstance(own, (IntLiteralType, FloatLiteralType,
                                        LiteralType))
               else member)
    return Landing(member, whole, read_as)


# --- the conversion -----------------------------------------------------------

def borrowed_path_element_message(name: str, index: int, *,
                                  arity: 'int | None' = None,
                                  copies: 'Iterable[int]' = ()) -> str:
    """The sentence for an owning sink that would take an element of a
    pointer tuple some binding of which borrows it from other storage, a
    fact of the whole function (`arity`: the sink takes the whole tuple of
    that many elements, whose remedy is a tuple copying the `copies`
    positions and handing the rest on -- `copy()` takes no tuple): the move
    would take the caller's object, and its copy has no render here yet."""
    copies = set(copies)
    what = (f"copy({name}[{index}])" if arity is None
            else "(" + ", ".join(f"copy({name}[{i}])" if i in copies
                                 else f"{name}[{i}]"
                                 for i in range(arity)) + ")")
    return (f"element {index} of '{name}' is borrowed from other storage "
            f"by a binding of '{name}', so handing it to a sink that takes "
            f"ownership is not yet supported here; use {what} there instead")


def moves_an_object(elems: 'tuple[Source, ...]') -> bool:
    """Whether a tuple source's element facts move an object out of it: a
    pointee, an inline reference element (a value element moves with
    whatever does), or one under a mixed element (`Source.mixed`)."""
    return any((el.movable and (el.pointer_held or _holds_reference(el)))
               or (el.mixed and el.elems is not None
                   and moves_an_object(el.elems))
               for el in elems)


def _holds_reference(el: Source) -> bool:
    # A nested tuple is a value type that holds its reference leaves inline.
    t = el.analyzed_type or el.named_type
    return isinstance(t, TpyType) and contains_reference_type(unwrap_own(t))


def elementwise_plan(expr: THIRExpr, slot: Slot, types) -> Plan | None:
    """A tuple source some element of which its read moves, at an owning
    tuple slot, converted element by element as the scalar at each
    position converts, from its per-element facts (`Source.elems`): an
    element the read owns (one its record moves,
    `SourceRecord.element_moves`) moves out of its object at the read's
    last use, one some binding borrows is copied in (or kept as a pointer
    where the slot borrows it), a value element moves with the tuple. The
    plan states every leaf it copies in (`Plan.copied`). None for a source
    with no element facts -- and for one owning no pointee it can move,
    which converts whole."""
    elems = expr.source.elems if expr.source is not None else None
    if (elems is None or slot.elems is None
            or len(elems) != len(slot.elems)):
        return None
    if not moves_an_object(elems):
        return None
    built = per_element(expr, slot, types, take=TupleTake.PER_ELEMENT)
    if isinstance(built, Refuse):
        return None
    return Plan(built.expr, Effect.MOVE, copied=built.copied)


def read_moves(s: Source, *, movable: 'bool | None' = None) -> bool:
    """Whether a read moves out of its source: a movable read (`movable`,
    when given, for the read under its coercions), and of a pointer tuple
    only one whose element verdicts move an object; a mixed element
    (`Source.mixed`) where its own element verdicts move one."""
    if s.mixed:
        return s.elems is not None and moves_an_object(s.elems)
    return ((s.movable if movable is None else movable)
            and (s.elems is None
                 or not any(el.pointer_held for el in s.elems)
                 or moves_an_object(s.elems)))


def staged_own_return(slot: Slot, expr: THIRExpr, *,
                      explicit_copy: bool = False) -> bool:
    """An `Own` parameter its own `return` would move implicitly, returned
    where the result is staged first: the move is spelled. A capture
    reads the enclosing body's parameter: it moves only one whose binding
    is the result's storage itself (`std::optional<P>&&`, its payload
    maybe `@nocopy`); any other is copied
    (BUGS.md#nested-def-captured-own-return-copies). A narrowed read names
    the member's alias, which no `std::move` takes the parameter out of."""
    s, under = expr.source, expr.uncoerced.source
    return (not explicit_copy and slot.construct is SlotConstruct.RETURN
            and s is not None and under is not None and under.id_read
            and not under.narrowed and not moves_implicitly(slot, s)
            and (under.owned_param or under.owned_result_storage))


def tuple_moves(expr: THIRExpr, *, explicit_copy: bool = False,
                movable: 'bool | None' = None) -> bool:
    """Whether a conversion moves what its source holds inline -- a
    tuple's elements, a stored object: a read that moves (`read_moves`);
    never a fresh value, an rvalue already, nor an explicit copy. A
    `return` of a tuple's own name moves only the whole tuple C++'s
    `return` names: an element taken out of it is copied
    (BUGS.md#dying-owned-value-staged-result-copies)."""
    s = expr.source
    if explicit_copy or s is None or s.held is Held.FRESH:
        return False
    return read_moves(s, movable=movable)


def param_tuple_slot(t: TpyType, types, *, const: bool = False,
                     retained: bool = False) -> Slot:
    """A tuple parameter's slot, holding each element in its passing form
    (an `Own` element by value, a reference as its pointer); `retained`:
    the argument's compound statement keeps it (`Slot.retained`)."""
    slot = slot_for(t, SlotPosition.PARAM, types, result_const=const)
    assert slot is not None
    return replace(slot, retained=retained)


def local_slot(t: TpyType, form: BindingForm, types, *,
               construct: SlotConstruct = SlotConstruct.ASSIGN,
               const: bool = False,
               lifetime: SlotLifetime = SlotLifetime.NONE) -> Slot:
    """The slot of a local of type `t` held in its binding's `form`
    (`const`: the binding is const), written by `construct`; `lifetime`
    `REBIND_STORAGE` for a rebind that holds a fresh value in storage of
    its own."""
    slot = slot_for(t, SlotPosition.LOCAL, types, construct=construct,
                    form=form, result_const=const)
    assert slot is not None
    return slot if lifetime is SlotLifetime.NONE else replace(
        slot, lifetime=lifetime)


def store_slot(t: TpyType, types) -> Slot:
    """The slot of owned storage of type `t` an assignment fills (a
    container element, a copy's result)."""
    slot = slot_for(t, SlotPosition.STORE, types,
                    construct=SlotConstruct.ASSIGN)
    assert slot is not None
    return slot


def converted(expr: THIRExpr, slot: Slot, types, *,
              explicit_copy: bool = False,
              render: 'Callable[[TpyType], str] | None' = None,
              family: str = "tuple.",
              reason: 'Callable[[], str] | None' = None,
              loc=None) -> Plan:
    """THE convert-or-refuse wrapper: `expr` as `slot` takes it
    (`convert`), the type its construction builds spelled by the sink's
    `render` (`spelled`). A pair with no conversion rejects: under
    `family` + the refusal's key, or -- where the site names its
    statement's `reason` -- as that reason, the key noted under `family`
    (`stmt_reject_reason` reads it)."""
    plan = convert(expr, slot, types, explicit_copy=explicit_copy)
    if isinstance(plan, Refuse):
        if reason is None:
            plan.reject(expr.loc, family)
        note_detail(family + plan.key)
        raise ThirUnsupported(reason(), loc=loc, message=plan.message)
    if render is None:
        return plan
    return replace(plan, expr=spelled(plan, render))


def _storage_lift(value: THIRExpr, member: TpyType, *, move: bool = False,
                  materialize: 'bool | None' = None,
                  loc=None) -> THIRFormConvert:
    """The source lifted into the storage form of `member` (`ptr_to_optional`
    for an Optional, ...), moved or copied; never a union, which converts
    alternative by alternative (`_union_plan`), nor a tuple, which converts
    element by element."""
    return THIRFormConvert(result_type=member, value=value, form=Form.STORAGE,
                           move=move, materialize=materialize, loc=loc)


# The constructs whose conversion checks its copies (`_copy_permitted`).
# A member-init is not yet checked: one local-binding cell still copies
# undeclared there (TODO.md, "tuples convert per element through
# `convert`").
_CONSTRUCT_WORDS = {SlotConstruct.ASSIGN: "an assignment",
                    SlotConstruct.PASS: "an argument",
                    SlotConstruct.RETURN: "a return"}
_COPY_CHECKED = frozenset(_CONSTRUCT_WORDS)


def convert(expr: THIRExpr, slot: Slot, types, *,
            explicit_copy: bool = False) -> Plan | Refuse:
    """The render of `expr` at `slot`. `explicit_copy`: the source is
    copied, never moved -- the argument of a `copy()` the caller peeled, or
    a borrowed source whose copy sema warned about. A result spells that
    copy (`T(x)`); a field's assignment performs it. It grants no copy:
    that is the read's record (`copy_permitted`).

    A conversion that would copy an existing object no `copy()` spells and
    sema did not declare refuses (`copy_undeclared`): CPython would hand
    the object itself on. Decided once, on the leaves the plan says it
    copies (`_copy_permitted`)."""
    plan = _convert(expr, slot, types, explicit_copy=explicit_copy)
    if isinstance(plan, Refuse):
        return plan
    if slot.materializer is Materializer.DEDUCED:
        plan = _deduced(plan, slot)
    if slot.construct not in _COPY_CHECKED:
        return plan
    s = expr.source
    under = expr.uncoerced.source
    _check_records(expr, slot, s, under)
    if _copy_permitted(plan, slot, s, under) is not None:
        return Refuse("copy_undeclared")
    if (slot.materializer is Materializer.CALLER
            and plan.effect is Effect.PASS
            and (any(is_reference_leaf(t) for _, t in plan.copied)
                 or (s.temporary is False and under.temporary is False
                     and not under.prvalue
                     # A Final is a value type (Final admits no other).
                     and not (under.final_read and not slot.rvalue_only)
                     and (slot.representation is Representation.TRAIT
                          or under.id_read
                          or under.named_type is not None)))):
        # The copy an owned parameter's construction would make of a
        # reference leaf, of a named object, or of any lvalue at an open
        # `own_param_t<T>` (a `T&&` binds no lvalue; a prvalue binds it
        # as it is) is the caller's, into storage held for the call and
        # moved in -- held, not spelled inline, so it reads the value
        # before sibling arguments the compiler evaluates first can change
        # it; a trivially destructible value included. A `Final` global's
        # value cannot change, so it is passed as it is; a parameter that
        # binds an rvalue only (`slot.rvalue_only`) takes its prvalue copy
        # (a default argument cannot declare a held copy).
        if under.final_read and slot.rvalue_only:
            return replace(plan, expr=THIRDecayCopy(
                result_type=plan.expr.result_type, value=plan.expr,
                form=plan.expr.form, loc=plan.expr.loc))
        return replace(plan, effect=Effect.MATERIALIZE,
                       storage_request=StorageRequest(slot.type))
    return plan


def _deduced(plan: Plan, slot: Slot) -> Plan:
    """The converted value handed to a parameter whose type C++ deduces
    from it (`Materializer.DEDUCED`), as the slot's concrete twin takes it.

    Where the twin's destination holds a value -- every frame member but a
    reference one (direct-initialized, `frame_member_slot`), a call's value
    parameter -- the call site hands a prvalue, so the deduced type is the
    twin's and not a reference into the caller's storage: every argument
    the conversion passed as it is is copied (`auto(x)`), a call's result
    too (`max` returns an operand); of a prvalue, `auto` copies nothing in
    C++23. What a conversion built (a view's owned copy, a pointer form) is
    a prvalue of the slot's type already. A call's view parameter takes the
    twin's view; its reference parameter binds in place."""
    e = plan.expr
    if (slot.construct is not SlotConstruct.DIRECT_INIT
            and slot.representation is Representation.VIEW):
        if not has_view_param_form(slot.type) or e.form is Form.BORROW:
            return plan
        _witness("arg.protocol_view")
        return replace(plan, expr=THIRFormConvert(
            result_type=e.result_type, value=e, form=Form.BORROW, loc=e.loc))
    if not (slot.construct is SlotConstruct.DIRECT_INIT
            or slot.representation is Representation.STORAGE):
        return plan
    if plan.effect is not Effect.PASS:
        return plan
    _witness("arg.protocol_value_copy")
    return replace(plan, expr=THIRDecayCopy(result_type=e.result_type,
                                            value=e, loc=e.loc))


def owned_reference_paths(slot: Slot, prefix: ElemPath = ()
                          ) -> frozenset[ElemPath]:
    """The reference leaf paths (`is_reference_leaf`, sema's test) the
    slot owns: an OWNS leaf, a tuple's per element slot; none of a
    borrow-form tuple, whose elements are held by result."""
    if slot.elems is not None:
        out: set[ElemPath] = set()
        for i, e in enumerate(slot.elems):
            out |= owned_reference_paths(e, prefix + (i,))
        return frozenset(out)
    if slot.holds is not SlotHolds.OWNS:
        return frozenset()
    if bare_tuple(slot.type) is not None:
        return frozenset(prefix + p for p in reference_paths(slot.type))
    return frozenset({prefix}) if is_reference_leaf(slot.type) else frozenset()


def _check_records(expr: THIRExpr, slot: Slot, s: Source,
                   under: Source) -> None:
    """Every reference leaf the destination owns has its outcome in the
    read's record: sema decided it. A leaf without one is an internal
    error."""
    owned = owned_reference_paths(slot)
    if not owned:
        return
    rec = s.record if s.record is not None else under.record
    lacking = sorted(p for p in owned
                     if rec is None or not paths_overlap(p, rec.leaves))
    if lacking:
        value = f"the value '{s.name}'" if s.name else "the value"
        where = "" if lacking == [()] else "tuple element " + ", ".join(
            ".".join(str(i) for i in p) for p in lacking) + " of "
        loc = getattr(expr, "loc", None)
        line = f" at line {loc.line}" if loc is not None else ""
        raise internal_error(
            "copy.no_record",
            f"no ownership decision for {where}{value}{line} stored by "
            f"{_CONSTRUCT_WORDS[slot.construct]}", loc)



# The slots whose union the member-first core converts a member value
# into: an open `T` instantiation and a type-erased box decide their own.
_MEMBER_FIRST = frozenset({SlotHolds.OWNS, SlotHolds.VALUE, SlotHolds.BORROWS,
                           SlotHolds.POINTER, SlotHolds.RELOCATE})
# The slots whose own arms take the member (`m`) as a parameter: a
# reference or pointer binds the union a member value builds, and a slot no
# family admitted the source at (RELOCATE) keeps its refusal first.
_MEMBER_ARMS = frozenset({SlotHolds.BORROWS, SlotHolds.POINTER,
                          SlotHolds.RELOCATE})


def _landed_member(expr: THIRExpr, slot: Slot, st: TpyType, land: Landing,
                   types) -> 'TpyType | None':
    """The member sema landed a member value in at a union slot -- read
    once, here, and applied by the conversion -- or None for a value that
    is no member's (a whole union, a narrowed read of whole-union storage,
    absence, a union decided per instantiation) and for a slot that is no
    union."""
    union = _slot_union(st)
    if (union is None or slot.holds not in _MEMBER_FIRST
            or land.whole_binding or _whole_union_source(expr, union)):
        return None
    m = slot.union_member()
    if m is None:
        check_unlanded(union, _bare(expr.uncoerced.result_type), expr.loc)
        return None
    return unwrap_readonly(m)


def _member_slot(slot: Slot, m: TpyType, types) -> Slot:
    """The slot a member value is converted at -- the member's own storage,
    constructed as the union slot is (a result keeps its implicit move and
    its copies), retained where the union is. A parameter that owns nothing
    binds its union for the call only, so nothing it is handed moves in.
    Its element slots read their own recorded members."""
    msl = store_slot(m, types)
    lifetime = msl.lifetime
    if (slot.construct is SlotConstruct.PASS
            and not param_takes_ownership(slot.declared)):
        lifetime = slot.lifetime
    return at_landing_of(replace(
        msl, construct=slot.construct, implicit_move=slot.implicit_move,
        retained=slot.retained, lifetime=lifetime, union_part=True), slot)


def _member_plan(expr: THIRExpr, slot: Slot, st: TpyType, m: TpyType,
                 types, *, explicit_copy: bool,
                 in_place: bool = False) -> Plan | Refuse:
    """Member value `expr` converted at union member `m`'s own slot, as its
    scalar twin is there (the twin's copies, moves, checks and refusals),
    then built into the union (the union step, `_member_value`). Sema's
    coercion with C++ of its own (a checked narrowing, a widening) is the
    member's value already; a passthrough one is peeled and its value
    routed. `in_place`: the union is spelled around the value
    (`_member_value`)."""
    if _union_like(m):
        # A recursive alias's alternative that is a union of its own: the
        # wrapper's variant builds it from the value.
        return Plan(_as_member(expr, m), Effect.PASS)
    peeled: list[THIRExpr] = []

    def route(inner: THIRExpr) -> THIRExpr:
        peeled.append(inner)
        return inner

    stamped = expr.into_member(m, route)
    if stamped is not None and not peeled:
        return Plan(stamped, Effect.PASS)
    value = peeled[0] if peeled else expr
    plan = _convert(value, _member_slot(slot, m, types), types,
                    explicit_copy=explicit_copy, member_route=True)
    if isinstance(plan, Refuse):
        return plan
    return replace(plan, expr=_member_value(
        plan.expr, m, types, result_type=st, in_place=in_place,
        implicit_move=return_moves(slot, value)))


def _borrow_repr(expr: THIRExpr) -> bool:
    """`expr` reads its object through a representation of its own -- a
    pointer-repr Optional's pointer, a pointer-variant union -- which the
    slot's lift copies out (`ptr_to_optional`, `union_convert`); a copy
    constructor of the storage type does not take it."""
    t = expr.uncoerced.result_type
    return (expr.uncoerced.reads_raw_pointer
            or (t is not None and union_borrow_form(unwrap_readonly(t))
                is not None and expr.form is not Form.STORAGE))


def _convert(expr: THIRExpr, slot: Slot, types, *,
             explicit_copy: bool = False,
             member_route: bool = False) -> Plan | Refuse:
    s = expr.source
    under = expr.uncoerced.source
    # A recursive alias the slot names by its placeholder is its union.
    st = _resolve_plain_alias(slot.type, types)
    direct = slot.construct is SlotConstruct.DIRECT_INIT
    holds = slot.holds
    implicit = moves_implicitly(slot, s)
    # A lambda parameter the record moves is the lambda's own result, which
    # its result slot moves implicitly; any other move of one is a compiler
    # bug (`check_record_move`).
    assert not (s.movable and s.move_exception is MoveRow.LAMBDA_PARAM
                and not implicit), (
        "record moves a lambda parameter outside its result", s.name)

    if slot.open_same_t is not None:
        # The instantiation decides: a read passes through where the
        # parameter borrows; where it owns, a read at its last use moves on
        # and any other read is copied (reported at the instantiating call).
        _witness("call.open_same_t_arg")
        return Plan(replace(
            open_t_convert(expr, slot.open_same_t, OpenTSink.PASS),
            # An open-`T` parameter form's last use, or a name owning its
            # value (an `Own[T]` parameter, an owning local) sema lets move.
            open_t_last=s.open_last and (_open_param_read(s) or s.movable),
            open_slot_last=s.slot_last),
            Effect.PASS)

    def passes(lands: TpyType) -> Plan:
        """The slot's own construction takes the source as it renders,
        building `lands` from it: a copy of an existing object unless the
        construction moves it (an id-expression naming the result body's
        own object, moved by its `return`)."""
        moves = return_moves(slot, expr)
        copies = _existing_object(s, moved=moves)
        # The implicit move takes no subclass object: its base part is
        # moved out explicitly.
        return Plan(as_base(expr, lands, types, moved=moves) or expr,
                    Effect.PASS,
                    copied=tuple(leaves_at(lands, ())) if copies else ())

    # A tuple holding an element the slot owns by pointer does not take
    # the source as it renders: each pointee is copied in (the borrow ->
    # storage tuple lift).
    lifts_pointees = _owned_elem_by_pointer(
        s, storage_type(expr.result_type), slot)

    def lift_pointees(take: TupleTake = TupleTake.COPY) -> Plan | Refuse:
        built = per_element(expr, slot, types, take=take)
        if isinstance(built, Refuse):
            return built
        return Plan(built.expr, Effect.MOVE if take is TupleTake.MOVE_WHOLE
                    else Effect.COPY, copied=built.copied)

    value_t = expr.uncoerced.result_type
    if (slot.lifetime is SlotLifetime.OUTLIVES_FRAME
            and slot.representation is not Representation.VIEW
            and lands_in_view_member(st, value_t)
            and (_resolved_str_value(value_t, types) is not None
                 or _resolved_bytes_value(value_t, types) is not None)):
        # A str / bytes view the result wraps (a union's view member, an
        # Optional's view inner) has no lifetime check: sema's covers a
        # bare view only (BUGS.md#view-return-wrapped-slot-unchecked). A
        # union's view member takes nothing but a literal, built by the
        # literal arm; an Optional's takes a view, never an owned buffer.
        if isinstance(unwrap_readonly(st), UnionType):
            return Refuse("union_view_insert")
        if under.held in (Held.STORAGE, Held.FRESH):
            return Refuse("borrow_source")
    rt_lowered = storage_type(expr.result_type)
    narrowed = s.held_by_deref is not None
    land = landing(s.binding, s.named_type, s.analyzed_type, st, types,
                   unwrapped=narrowed and expr.reads_unwrapped)
    m = (None if member_route
         else _landed_member(expr, slot, st, land, types))
    if m is not None and holds not in _MEMBER_ARMS:
        # The member-first core: a value of one member converts at that
        # member's slot, as its scalar twin does.
        return _member_plan(expr, slot, st, m, types,
                            explicit_copy=explicit_copy)
    # A tuple whose owning sink moves some leaves and copies the rest
    # converts element by element, never whole.
    mixed = (under.record is not None
             and under.record.disposition is Disposition.MIXED
             and under.elems is not None)
    if (under.must_copy and under.copy_type is not None
            and not _borrow_repr(expr) and not mixed
            and slot.construct is SlotConstruct.RETURN
            and holds in (SlotHolds.OWNS, SlotHolds.VALUE)
            and not lends_elements(slot)):
        # Sema declared a copy of this read (a name a closure still reads):
        # the result spells it, since its own construction would move. A
        # borrow-form result's copy is its element rows'; a tuple's
        # pointees copy in through the lift, as the value slot's do, and so
        # does an element held in another form (a union's member).
        if lifts_pointees or tuple_forms_differ(expr, slot, types):
            return lift_pointees()
        return Plan(THIRCopy(result_type=storage_type(expr.result_type),
                             value=expr, form=Form.STORAGE, loc=expr.loc),
                    Effect.COPY, copy_type=under.copy_type)

    declared = _copy_declared(s, under)
    if lends_elements(slot):
        return _to_borrow_tuple(expr, s, slot, types,
                                movable=under.movable and not under.must_copy,
                                implicit=implicit,
                                explicit_copy=explicit_copy)
    if holds is SlotHolds.VALUE:
        if lifts_pointees or mixed or tuple_forms_differ(expr, slot, types):
            # Where sema declared that copy; one its record moves some
            # element of converts element by element, each as its leaf
            # says. (A union, open `T` or nested element held in its borrow
            # form converts the same way, element by element.)
            tmv = tuple_moves(expr, explicit_copy=explicit_copy)
            if tmv:
                per_elem = elementwise_plan(expr, slot, types)
                if per_elem is not None:
                    return per_elem
            if not declared and slot.construct is not SlotConstruct.RETURN:
                # A store's copy is its store check's; a result's is the
                # one check in `convert`.
                return Refuse("tuple_source")
            # A tuple the read moves out of hands each inline element on,
            # as its whole would.
            return lift_pointees(TupleTake.MOVE_WHOLE if tmv
                                 else TupleTake.COPY)
        owner = expr.uncoerced
        if (slot.retained and _statement_fresh(owner.source)
                and (slot.representation is Representation.VIEW
                     or holds_borrowing_view(st))):
            # A view its statement keeps views storage the statement holds:
            # the fresh owner is held, the view built over it.
            return Plan(expr, Effect.MATERIALIZE,
                        storage_request=StorageRequest(
                            owner.source.copy_type
                            or unwrap_readonly(owner.result_type),
                            held=owner))
        # A value slot's own construction / assignment takes the source as
        # it renders (an owned string assigns from a view), except an owned
        # buffer whose storage takes no view.
        owned = view_to_owned(expr, slot, types)
        if owned is not None:
            return owned
        st_u = unwrap_readonly(st)
        open_t = _bare_open_t(by_value_optional_payload(st_u) or st_u)
        if isinstance(open_t, TypeParamRef):
            # A value-form open `T` slot (or its by-value Optional) takes a
            # param-form read as the storage it builds
            # (`param_to_storage<T>`), and a borrow of an existing `T` (a
            # loop variable over a vararg pack) as its copy.
            # An assignment hands the read to the storage's own assignment
            # (`param_to_assign<T>`), which reuses what it holds.
            lifted = open_param_result(
                expr, slot, open_t,
                sink=(OpenTSink.ASSIGN
                      if slot.construct is SlotConstruct.ASSIGN
                      else OpenTSink.STORAGE))
            if lifted is not None:
                return lifted
            if s.held is Held.BORROWED and not under.movable:
                return Plan(open_t_convert(expr, open_t, OpenTSink.STORAGE),
                            Effect.COPY, copied=tuple(leaves_at(open_t, ())))
        if (isinstance(st_u, PtrType)
                and isinstance(storage_type(expr.result_type), OptionalType)):
            # A pointer parameter points at what an Optional holds: its
            # borrow form.
            return _to_pointer(expr, s, OptionalType(st_u.pointee),
                               storage_type(expr.result_type), types)
        if (not explicit_copy and under.movable
                and not lands_in_indirection(st, value_t)
                and (direct or (slot.construct is SlotConstruct.RETURN
                                and not implicit)
                     or (slot.construct in (SlotConstruct.ASSIGN,
                                            SlotConstruct.COPY_INIT)
                         and (not under.id_read
                              or _name_move_takes(expr, value_t)))
                     or (slot.construct is SlotConstruct.PASS
                         and slot.representation
                         is Representation.STORAGE
                         and (slot.lifetime
                              is not SlotLifetime.FULL_EXPRESSION
                              or param_takes_ownership(slot.declared))))):
            # The frame's own value at its last use moves. A return moves
            # an id-expression implicitly, so only a read it does not move
            # (a consuming method's `(*this)`, a staged result) is moved
            # out explicitly. An assignment or a declaration moves a value
            # that is no name (an element its read owns) and a name at its
            # last use whose storage the move takes, an argument held as its
            # own storage (an owned tuple parameter's element) what it is
            # handed. A slot whose member only refers to the source (a
            # `Ptr`, a view) takes its address and consumes nothing. A
            # conversion builds its result already: what it converts is
            # what moves.
            if expr.uncoerced is not expr:
                return Plan(expr.moved_under_coercions(), Effect.MOVE)
            return Plan(THIRMove(value=expr, result_type=st,
                                 form=Form.STORAGE, loc=expr.loc),
                        Effect.MOVE)
        return passes(st)

    if holds is SlotHolds.ERASED:
        # The erasing coerce builds the box: a movable source under it moves
        # into the box (`make_any(std::move(n))`), a result's included -- the
        # return's implicit move takes the box, not its payload. An `Any`
        # name returned as it is moves implicitly.
        if under.movable and (slot.construct is not SlotConstruct.RETURN
                              or expr.uncoerced is not expr):
            return Plan(expr.moved_under_coercions(), Effect.MOVE)
        return Plan(expr, Effect.PASS)

    borrow_tuple = (s.held is Held.BORROWED
                    and isinstance(rt_lowered, TupleType))
    b = s.binding
    # A source read whole as the slot's own Optional / union is that type,
    # whatever its narrowed read would be; a narrowed Optional read whole
    # is the Optional its storage holds.
    rt_whole = (st if land.whole_binding
                else storage_type(s.named_type)
                if narrowed and not expr.reads_unwrapped
                and s.named_type is not None
                else rt_lowered)

    param_t = s.param_type
    if (holds in (SlotHolds.OWNS, SlotHolds.TRAIT) and param_t is not None
            and _opt_view_arg_shim(param_t, st, types)):
        # A borrowed `optional<view>` PARAM into an owned `optional<str>`
        # slot -- a storage slot, or a `T | None` trait instantiated at the
        # owner (`opt_val_or_ptr_t<str>`): the view->owned shim.
        return Plan(THIROptViewArg(result_type=st, name=b.name,
                                   form=Form.VALUE, loc=expr.loc),
                    Effect.COPY, row="optview_shim")

    if holds is SlotHolds.TRAIT:
        slot_opts = [generic_opt_trait_type(t)
                     for t in (slot.declared, slot.type)]
        if (slot.trait is TraitAbi.OPT_VAL_OR_PTR and not slot.const
                and not any(o is not None and readonly_access(o.inner)
                            for o in slot_opts)
                and _trait_form_read(s, expr) and _trait_const_read(s, expr)):
            # `opt_val_or_cptr_t<T>` is a `const T*` at a reference `T`,
            # which the mutable form does not take.
            return Refuse("const_source")
        if (slot.lifetime is SlotLifetime.REBIND_STORAGE
                and slot.trait is TraitAbi.OPT_VAL_OR_PTR):
            # A fresh value a generic `T | None` local's write holds whole:
            # at a pointer instantiation in storage of the write's own, at
            # a value one in the local itself.
            return Plan(expr, Effect.MATERIALIZE,
                        storage_request=StorageRequest(st))
        lifted = open_param_result(expr, slot)
        if lifted is not None:
            return lifted
        held_t = unwrap_readonly(unwrap_ref_type(expr.result_type))
        if (slot.lifetime is SlotLifetime.FULL_EXPRESSION
                and isinstance(unwrap_readonly(st), UnownedParam)
                and type(held_t) is TypeParamRef and s.prvalue):
            # An open `T` result at a parameter of `T`'s storage form (a
            # nested call inferred as the twin): a reference at `T = P`, a
            # fresh value at `T = Own[P]`, which the parameter's reference
            # does not bind. It is held for the call in its own form
            # (`val_or_ref_t<T>`), as the twin holds the fresh `P`.
            return Plan(expr, Effect.MATERIALIZE,
                        storage_request=StorageRequest(RefType(held_t)))
        declared_t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(
            slot.declared)))
        if (isinstance(declared_t, OptionalType)
                and isinstance(st, OptionalType)
                and s.held is Held.BORROWED
                and has_view_param_form(unwrap_readonly(st.inner))):
            # A view at a `T | None` parameter instantiated at its owner:
            # `opt_val_or_ptr_t<str>` is `std::optional<std::string>`, which a
            # view does not convert to without an allocation.
            return Refuse("generic_arg_shape", by_slot=True)
        # A `T | None` parameter still open at this call (its
        # `opt_val_or_ptr_t<T>` trait), or instantiated at a reference type
        # (whose Optional is a pointer).
        open_opt = (slot.lifetime is SlotLifetime.FULL_EXPRESSION
                    and isinstance(declared_t, OptionalType)
                    and (slot.trait is TraitAbi.OPT_VAL_OR_PTR or _ptr_opt(st))
                    and not isinstance(s.analyzed_type, NoneType))
        if (slot.trait is TraitAbi.OPT_VAL_OR_PTR
                and slot.construct is not SlotConstruct.PASS
                and isinstance(unwrap_readonly(rt_whole), PtrType)):
            # A `Ptr[T]` is a nullable source too: its pointer at a reference
            # `T`, a copy of its pointee at a value one, as from a pointer
            # into a storage Optional; the pointee stays the caller's.
            return Plan(THIRFormConvert(
                result_type=st, value=expr, form=Form.STORAGE,
                trait=TraitAbi.OPT_VAL_OR_PTR, is_const=slot.const,
                move=False, loc=expr.loc), Effect.LIFT)
        if (slot.trait is TraitAbi.OPT_VAL_OR_PTR
                and slot.construct is not SlotConstruct.PASS
                and isinstance(unwrap_readonly(rt_whole), OptionalType)
                and not isinstance(s.analyzed_type, NoneType)):
            if _trait_form_read(s, expr):
                # The slot's own form: an id-expression moves where the
                # result's `return` takes it, any other read is copied.
                return Plan(expr, Effect.PASS)
            if not _lendable(s) and (
                    s.held is Held.STORAGE
                    or generic_opt_trait_type(expr.result_type) is None):
                # A storage Optional dying with its statement: at a
                # reference `T` the slot would point into it. A local's `T`
                # carries no bound to tell a `ValueType` one, so every `T`
                # refuses. A value already in the trait form (a ternary of
                # trait arms) converts as itself.
                return Refuse("borrow_source")
            # A storage Optional (a field, an element) or a pointer into
            # one: the copy at a value `T`, the payload's address at a
            # reference one.
            return Plan(THIRFormConvert(
                result_type=st, value=expr, form=Form.STORAGE,
                trait=TraitAbi.OPT_VAL_OR_PTR, is_const=slot.const,
                move=(not explicit_copy and under.movable
                      and s.held is not Held.FRESH),
                loc=expr.loc), Effect.LIFT)
        # The instantiation decides whether the slot points into the source
        # or holds its value: a tuple element's `val_or_ptr_t<T>` over an
        # open `T` the source holds inline, and a still-open `T | None`
        # parameter's `opt_val_or_ptr_t<T>` given an open `T`. The source must
        # outlive the slot.
        lift_trait = (
            TraitAbi.VAL_OR_PTR
            if slot.trait is TraitAbi.VAL_OR_PTR and s.trait is None else
            TraitAbi.OPT_VAL_OR_PTR
            if (slot.trait is TraitAbi.OPT_VAL_OR_PTR
                and not isinstance(s.analyzed_type, NoneType)
                and not isinstance(rt_whole, OptionalType)) else None)
        if lift_trait is not None:
            # A `T | None` result or local over a `ValueType`-bounded `T`
            # is a value Optional at every instantiation: it copies its
            # source, so the source need not outlive it.
            trait_holds_value = (lift_trait is TraitAbi.OPT_VAL_OR_PTR
                                 and slot.construct is not SlotConstruct.PASS
                                 and unwrap_readonly(st.inner).is_value_type())
            if not _lendable(s) and not trait_holds_value:
                return Refuse("borrow_source")
            if lift_trait is TraitAbi.OPT_VAL_OR_PTR and _open_param_read(s):
                # `opt_val_or_ptr_t<T>` is `std::optional<T>` at a value `T`,
                # which a view-family instantiation's parameter (a view)
                # does not convert to; no template-level form serves both.
                return Refuse("generic_arg_slot", by_slot=True)
            # The body's own object at the result's `return` moves in, as
            # the twin's `return x;` moves into its `std::optional`.
            moves = (lift_trait is TraitAbi.OPT_VAL_OR_PTR and implicit
                     and not explicit_copy and under.movable)
            return Plan(open_trait_lift(expr.moved() if moves else expr, st,
                                        lift_trait,
                                        is_const=slot.const or s.const),
                        Effect.MOVE if moves else Effect.LIFT)
        if open_opt:
            # An open Optional's trait at a reference-typed (or still open)
            # `T` is its borrow form: a pointer at the caller's object.
            return _to_pointer(expr, s, st, rt_whole, types,
                               const=slot.const, lifetime=slot.lifetime)
        # A value-typed instantiation is taken by value
        # (`param_val_or_ref_t<std::string>` owns its copy), so its
        # statement holds nothing, where the monomorphic twin's `str`
        # parameter is a view whose owner is held; at a still-open `T` a
        # lent lvalue would be copied at a value instantiation.
        if not st.is_value_type() and not contains_type_param(st):
            lent = _reference_param_plan(expr, s, slot, st, types)
            if lent is not None:
                return lent
        # An open `-> T` result (`val_or_ref_t<T>`, `Send[T]` / `Sync[T]`
        # included): a reference at a reference `T`.
        open_result_t = _open_val_or_ref_result(slot, st)
        if (not explicit_copy and not implicit
                and slot.construct is SlotConstruct.RETURN
                and (under.movable
                     or (slot.trait is TraitAbi.YIELD_SLOT and s.open_last
                         and _open_param_read(s)))):
            if slot.trait is TraitAbi.YIELD_SLOT:
                # A generator's yield slot moves a value instantiation in
                # and lends a reference one: the frame outlives the step.
                return Plan(THIRFormConvert(result_type=st, value=expr,
                                            form=Form.STORAGE, move=True,
                                            is_const=slot.const,
                                            trait=TraitAbi.YIELD_SLOT,
                                            loc=expr.loc), Effect.MOVE)
            # The frame's own value at its last use, read through a deref:
            # a result moves it out (an id-expression moves implicitly).
            moved = THIRMove(value=expr, result_type=st, form=Form.STORAGE,
                             loc=expr.loc)
            if open_result_t is not None:
                # Moved out of storage the call owns: as fresh as `copy()`.
                return Plan(open_t_convert(moved, open_result_t,
                                           OpenTSink.FRESH_RETURN),
                            Effect.MOVE, row="open_tparam_fresh")
            return Plan(moved, Effect.MOVE)
        if (slot.trait is TraitAbi.YIELD_SLOT and s.slot_last
                and not explicit_copy):
            # An open-result local at its last use: at a value storage
            # type the step takes the local's own snapshot over.
            return Plan(THIRFormConvert(result_type=st, value=expr,
                                        form=Form.STORAGE,
                                        is_const=slot.const,
                                        trait=TraitAbi.YIELD_SLOT,
                                        open_slot_last=True,
                                        loc=expr.loc), Effect.PASS)
        if (open_result_t is not None
                and (not _lendable(s)
                     or (s.owns_object and not s.captured
                         and s.param_type is None
                         and not s.open_t_binding
                         and s.named_type is not None
                         and type(unwrap_readonly(unwrap_ref_type(
                             s.named_type))) is TypeParamRef))):
            # A value no storage outlives the call (the twin's
            # `-> readonly[C]` refuses it as `borrow_source`) -- a
            # temporary, or a local holding its own `T` (`storage_t<T>`):
            # at a reference `T` the result's reference would bind it. A
            # parameter, an open-result local and a `T | None` local's
            # payload borrow there.
            return Plan(open_t_convert(expr, open_result_t,
                                       OpenTSink.FRESH_RETURN),
                        Effect.PASS, row="open_tparam_fresh")
        return Plan(expr, Effect.PASS)

    if holds is SlotHolds.BORROWS:
        # A reference binds storage the caller can still reach: an object
        # of the slot's type, read as it is.
        if (slot.lifetime is SlotLifetime.FULL_EXPRESSION
                and isinstance(unwrap_readonly(st), UnionType)
                and (m is not None or not _same_type(rt_whole, st, types))
                # A narrowed name binds bare: the member alias it reads
                # converts into the union.
                and not s.narrowed):
            # A union parameter given one member's value binds the union
            # built from it, explicitly: a bare member would leave the
            # callee's overload set to C++'s own ranking. A const reference
            # binds it as a temporary of the full expression; a mutable one
            # binds no rvalue and is lent storage.
            if not _builds_one_member(st, rt_whole, s, types, m):
                return Refuse("union_member", by_slot=True)
            value, copied = expr, ()
            if m is not None:
                # The union is spelled around the member value only where
                # the parameter binds it as a temporary of the full
                # expression.
                built = _member_plan(
                    expr, slot, st, m, types, explicit_copy=explicit_copy,
                    in_place=slot.const and not slot.retained)
                if isinstance(built, Refuse):
                    return built
                value, copied = built.expr, built.copied
            if slot.const and not slot.retained:
                return Plan(THIRInlineTemp(
                    result_type=st, value=value, form=Form.STORAGE,
                    lifetime=SeatLifetime.FULL_EXPRESSION, loc=expr.loc),
                            Effect.LIFT, copied=copied)
            return Plan(value, Effect.MATERIALIZE, copied=copied,
                        storage_request=StorageRequest(st))
        if m is not None:
            # A narrowed member value binds the union its own conversion
            # builds from it: a mutable reference binds no rvalue and is
            # lent storage.
            built = _member_plan(expr, slot, st, m, types,
                                 explicit_copy=explicit_copy)
            if isinstance(built, Refuse) or slot.const:
                return built
            return Plan(built.expr, Effect.MATERIALIZE, copied=built.copied,
                        storage_request=StorageRequest(st))
        lent = _reference_param_plan(expr, s, slot, st, types)
        if lent is not None:
            return lent
        if (slot.lifetime is SlotLifetime.FULL_EXPRESSION
                and not _lendable(s)):
            # A parameter holds its argument for the call only, and a
            # temporary lives that long: a `const T&` binds it as it is,
            # as any reference binds the object a borrowed result names.
            return Plan(expr, Effect.PASS)
        if not _lendable(s):
            # Only storage known to outlive the statement binds: a value
            # that dies with it -- or whose lifetime nothing states --
            # would leave the reference dangling. Sema refuses most such
            # sources, not all
            # (BUGS.md#borrow-return-of-owning-result-passes-sema,
            # BUGS.md#rvalue-container-subscript-is-borrow).
            return Refuse("borrow_source")
        pointee = (expr.pointee_read()
                   if slot.lifetime is not SlotLifetime.FULL_EXPRESSION
                   else None)
        if pointee is not None:
            # A reference that is no call parameter binds the object an
            # element read holds the pointer of.
            return Plan(pointee, Effect.PASS)
        return Plan(expr, Effect.PASS)

    if holds is SlotHolds.POINTER:
        union = _slot_union(st)
        wrapper_opt = (isinstance(unwrap_readonly(st), OptionalType)
                       and union is not None and union.needs_wrapper())
        if m is not None and (
                slot.lifetime is SlotLifetime.REBIND_STORAGE
                or (slot.lifetime is SlotLifetime.FULL_EXPRESSION
                    and wrapper_opt)):
            # A fresh member value a rebind holds, or one a wrapper's
            # Optional pointer form is lent for the call: the union built
            # from it, as the member-first core builds it, in storage of
            # its own -- the rebind's, or a temporary of the full
            # expression.
            built = _member_plan(expr, slot, union, m, types,
                                 explicit_copy=explicit_copy)
            if isinstance(built, Refuse):
                return built
            return Plan(built.expr, Effect.MATERIALIZE, copied=built.copied,
                        storage_request=StorageRequest(union))
        if m is not None and slot.lifetime is SlotLifetime.NONE and wrapper_opt:
            # A result has no storage for the union a member value builds:
            # pointing at it would dangle.
            return Refuse("borrow_source")
        return _to_pointer(expr, s, st, rt_whole, types, const=slot.const,
                           lifetime=slot.lifetime, member=m)

    if holds is SlotHolds.RELOCATE:
        # No conversion is known for this slot: only an owned value moves
        # in whole. A raw `T*` read moves the pointee the read did not
        # deref, and a borrow tuple's borrowed element must materialize.
        if not under.movable or s.pointer_held or borrow_tuple:
            return _refuse_lift(s.held)
        if m is not None:
            # A member value moves into the member sema landed it in,
            # converted there as its scalar twin is.
            return _member_plan(expr, slot, st, m, types,
                                explicit_copy=explicit_copy)
        return Plan(THIRMove(value=expr, result_type=st, form=Form.STORAGE,
                             loc=expr.loc), Effect.MOVE)

    # OWNS: a storage slot.
    member = land.member
    if (member == st and not land.whole_binding
            and not (b is not None and b.reads_as_pointer)):
        # A source whose analyzed type is still pending (a literal-seeded
        # local) lands in the part its LOWERED type names.
        member = absorbed_member(st, rt_lowered, types)
    member = _bare_open_t(member)
    # A value the conversion of the source built is an rvalue already.
    mv = (tuple_moves(expr, explicit_copy=explicit_copy,
                      movable=under.movable)
          or staged_own_return(slot, expr, explicit_copy=explicit_copy))
    # A raw pointer read at a pointer-repr Optional slot is that Optional's
    # borrow form, lifted whole.
    rt = (member if land.whole_binding or (
        s.pointer_held and member == st and _ptr_opt(st)) else rt_lowered)

    if slot.construct is SlotConstruct.RETURN:
        # A result is copy-initialized from the source: an rvalue, an
        # object a call hands back, or the binding's own name (an
        # id-expression, which moves implicitly) is taken as it renders.
        # Any other stored object is copied out explicitly -- or moved,
        # where it is the frame's own at its last use. A value type's
        # copy-initialization is its copy, whatever the source.
        if (record_like(member, types) and not s.pointer_held
                and _absorbs(member, rt, types)):
            if s.held is Held.FRESH or (not explicit_copy and (
                    s.held is Held.VALUE or implicit
                    or (s.id_read and not mv))):
                return passes(member)
            if mv:
                return Plan(as_base(expr, member, types, moved=True)
                            or THIRMove(result_type=expr.result_type,
                                        value=expr, form=expr.form,
                                        loc=expr.loc),
                            Effect.MOVE)
            if not explicit_copy and member.is_value_type():
                return passes(member)
            if s.copy_type is not None:
                return Plan(THIRCopy(result_type=rt_lowered, value=expr,
                                     form=Form.STORAGE, loc=expr.loc),
                            Effect.COPY, copy_type=s.copy_type,
                            copied=tuple(leaves_at(member, ())))

    if (slot.materializer is Materializer.CALLEE and not s.pointer_held
            and (_same_type(rt, member, types)
                 or (record_like(member, types)
                     and _record_slice_upcast_ok(rt, member, types)))
            and not (s.held is Held.BORROWED
                     and _same_viewfam(rt, member, types))
            and not (isinstance(member, TypeParamRef)
                     and (s.param_type is not None
                          or _open_param_read(s)))):
        # The callee's own overload copies an lvalue of the slot's type;
        # one at its last use moves in. (An open `T` parameter is read in
        # its parameter form, a view where `T` is `str`: its storage form
        # is spelled below.)
        if mv and not implicit:
            return Plan(THIRMove(value=expr, result_type=member,
                                 form=Form.STORAGE, loc=expr.loc),
                        Effect.MOVE)
        return Plan(expr, Effect.PASS)
    tuple_member = (isinstance(member, TupleType) and slot.elems is not None
                    and len(slot.elems) == len(member.element_types))

    def stored_tuple() -> Plan | Refuse:
        """A tuple into the slot's own tuple storage: whole where the
        source holds every element as the slot does, else element by
        element. A consuming store moves the tuple VALUE (inline elements
        move, pointees copy), never a pointee, which is the caller's
        object."""
        if mv:
            per_elem = elementwise_plan(expr, slot, types)
            if per_elem is not None:
                return per_elem
        if not tuple_forms_differ(expr, slot, types):
            return Plan(expr.moved() if mv else expr,
                        Effect.MOVE if mv else Effect.COPY,
                        copied=(_owned_by_pointer(s, rt_lowered, slot)
                                if mv else tuple(leaves_at(member, ()))))
        built = per_element(
            expr, slot, types,
            take=TupleTake.MOVE_WHOLE if mv else TupleTake.COPY)
        if isinstance(built, Refuse):
            return built
        return Plan(built.expr, Effect.MOVE if mv else Effect.COPY,
                    copied=built.copied)

    if (tuple_member and (mixed or tuple_forms_differ(expr, slot, types))
            and (mv or not any(types.ctx.is_type_non_copyable(storage_type(e))
                               for e in member.element_types))):
        # A nested or union element held in its borrow form: no whole
        # assignment takes it, whatever the outer types say.
        return stored_tuple()
    # A record or container read as the object is the storage a slot of
    # its own type takes -- not a union's reference member, into which a
    # borrow converts (a value object is its own storage).
    own_slot = member == st and not (slot.union_part
                                     and not member.is_value_type())
    stored = (s.held in (Held.STORAGE, Held.FRESH)
              or isinstance(rt, NoneType)
              or (s.held in (Held.VALUE, Held.BORROWED) and own_slot
                  and record_like(member, types) and not s.pointer_held))
    if _same_type(rt, member, types) and stored:
        if mv and not implicit:
            return Plan(THIRMove(value=expr, result_type=member,
                                 form=Form.STORAGE, loc=expr.loc),
                        Effect.MOVE)
        return passes(member)
    ptr_union = _eligible_ptr_union(member, types) is not None
    # A non-union value sema coerced into the union is no borrow form: it
    # lands in its member, which the union's storage takes.
    ptr_lift = (rt == member and (_ptr_opt(member) or ptr_union)
                and not _coerced_into_member(expr, member))
    if (mv and not ptr_lift and not borrow_tuple
            and not (s.held is Held.BORROWED
                     and _same_viewfam(rt, member, types))
            and not record_like(member, types)
            and not isinstance(member, TypeParamRef)
            and not s.pointer_held
            and _absorbs(member, rt, types)):
        # An owned value-typed name at its last use moves in whole (a view
        # of someone else's buffer owns nothing to move). A pointer-repr
        # tuple is not: its borrowed element must materialize through the
        # moving lift below.
        if implicit:
            return passes(member)
        return Plan(THIRMove(value=expr, result_type=member,
                             form=Form.STORAGE, loc=expr.loc), Effect.MOVE)
    if (not mv and not ptr_lift
            and not isinstance(member, TypeParamRef)
            and not s.pointer_held
            and _absorbs(member, rt, types)
            and (s.held is not Held.BORROWED
                 or (own_slot and record_like(member, types)))):
        # A value / owned rvalue, or a REFERENCE borrow of a record or
        # container at its own slot: the slot's copy or converting
        # assignment takes it as it is. (Inside an Optional / union the
        # borrow still converts to the member's storage.)
        return passes(member)
    if isinstance(member, TypeParamRef) and s.trait is not None:
        # An open `T` held through its trait (a tuple element's
        # `val_or_ptr_t<T>`) is a pointer at a reference-typed
        # instantiation: its storage is constructed explicitly, which
        # copies the pointee (a moved read moves only a value).
        return Plan(_storage_lift(expr.moved() if mv else expr, member,
                                  loc=expr.loc),
                    Effect.MOVE if mv else Effect.COPY,
                    copied=() if mv else tuple(leaves_at(member, ())))
    if isinstance(member, TypeParamRef):
        if not mv:
            # A parameter-form read builds the member's storage, a
            # member-init's included, which takes the value over at the
            # parameter's last use (`param_consume`).
            lifted = open_param_result(expr, slot, member)
            if lifted is not None:
                return lifted
        if slot.construct is SlotConstruct.RETURN or (direct and not mv):
            # A member-init constructs an open `T` from the param form
            # itself; a result copy-initializes its storage form from the
            # source as it renders, a movable read that is no id-expression
            # moved out.
            if mv and not implicit:
                return Plan(THIRMove(value=expr, result_type=member,
                                     form=Form.STORAGE, loc=expr.loc),
                            Effect.MOVE)
            return passes(member)
    if not mv and isinstance(member, TupleType) and any(
            types.ctx.is_type_non_copyable(storage_type(e))
            for e in member.element_types):
        # A whole-tuple copy of an element that cannot be copied.
        return _refuse_lift(s.held)
    if tuple_member:
        # The tuple into the slot's own storage: whole where the source
        # holds each element as the slot does, else element by element.
        return stored_tuple()
    if not _lift_renders(member, rt, s.pointer_held, types):
        return _refuse_lift(s.held)
    if isinstance(member, TupleType):
        # A tuple member the slot spells no element slots for (a union's
        # alternative) converts at a storage slot of its own.
        inner = _convert(expr, slot_for(member, SlotPosition.STORE, types,
                                        construct=SlotConstruct.ASSIGN),
                         types, explicit_copy=explicit_copy or not mv)
        if isinstance(inner, Refuse):
            return inner
        return Plan(inner.expr, Effect.MOVE if mv else Effect.COPY,
                    copied=(_owned_by_pointer(s, rt_lowered, slot)
                            if mv else tuple(leaves_at(member, ()))))
    # A reference-axis source is the object itself: nothing to
    # materialize (`THIRFormConvert.materialize`).
    moves = mv
    obj = record_like(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(
        expr.result_type))), types) if expr.result_type is not None else False
    value = expr
    if mv and isinstance(rt_lowered, TupleType):
        # A tuple owns only its INLINE elements; a pointer element borrows
        # an object the source does not own. A consuming store moves the
        # tuple VALUE (inline elements move, pointees copy), never the
        # pointee-moving lift, which would steal the caller's object.
        value = THIRMove(value=expr, result_type=expr.result_type,
                         form=expr.form, loc=expr.loc)
        moves = False
    based = (as_base(expr, member, types, moved=moves) if value is expr
             else None)
    if based is not None:
        return Plan(based, Effect.MOVE if moves else Effect.COPY,
                    copied=() if moves else tuple(leaves_at(member, ())))
    if (isinstance(member, TypeParamRef) and not moves and value is expr
            and slot.construct is not SlotConstruct.ASSIGN and under.prvalue):
        # A call's result at an open `T` is a prvalue at one instantiation
        # and a reference at another (`val_or_ref_t<T>`, a callable value's
        # `returns_form<T>`): its decay-copy takes the prvalue as it is and
        # copies the reference, as each concrete twin does.
        return Plan(THIRDecayCopy(result_type=member, value=expr,
                                  form=Form.STORAGE, loc=expr.loc),
                    Effect.COPY, copied=tuple(leaves_at(member, ())))
    if isinstance(unwrap_qualifiers(member), UnionType):
        if s.union_borrowed is False:
            # A read of the union's own storage (a loop element, a field)
            # has no borrow form to convert: its storage would copy-assign
            # whole, which no row here renders yet
            # (BUGS.md#storage-union-element-at-mutable-borrow-slot).
            return _refuse_lift(s.held)
        planned = _union_plan(value, member, source_form=Form.BORROW,
                              form=Form.STORAGE, move=moves)
        if isinstance(planned, Refuse):
            return planned
        lift: THIRExpr = planned
        if value is expr:
            # Under a moving verdict, member fallbacks (an alternative whose
            # C++ move may be deleted) are not copies of the moved value,
            # even when every member fell back
            # (BUGS.md#union-nonmovable-member-silent-copy); a copy verdict
            # copies the union's objects.
            if moves:
                return Plan(planned, Effect.MOVE)
            return Plan(planned, Effect.COPY,
                        copied=(tuple(leaves_at(member, ()))
                                if _copies_object(planned) else ()))
    else:
        lift = _storage_lift(value, member, move=moves,
                             materialize=False if obj else None,
                             loc=expr.loc)
    return Plan(lift,
                Effect.MOVE if moves or value is not expr else Effect.COPY,
                copied=(_owned_by_pointer(s, rt_lowered, slot)
                        if value is not expr
                        else () if moves else tuple(leaves_at(member, ()))))
