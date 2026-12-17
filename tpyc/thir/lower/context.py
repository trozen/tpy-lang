"""Per-function lowering state: _Prescan, _NarrowScope, and _LowerCtx."""

from __future__ import annotations
import copy
import itertools
from collections.abc import (Callable, Iterable, Iterator, Mapping,
                             Set as AbstractSet)
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from enum import Enum, auto
from typing import TYPE_CHECKING, NamedTuple
from ..frame import (FrameCaptureKind, THIRFrameHolder, THIRResumableFrame,
                     classify_param_kind)
from ...parse.nodes import (TpyExpr, TpyForEach, TpyMatch,
                            TpyFunction, TpyGlobal, TpyTry,
                            TpyNamedExpr, TpyNestedDef, TpyStmt,
                            TpyTupleUnpack, TpyVarDecl,
                            TpyWith,
                            iter_capture_bindings, walrus_bindings)
from ...identity_map import IdentityMap, IdentitySet
from ...placement import PlacementTable
from ...sema.landings import Boundary, lookup as lookup_landing
from ...value_category import ElemPath
from ...prescan import scan_reassigned_vars
from ...typesys import (contains_type_param, generic_opt_trait_type, trait_form_local, pointer_repr_optional, union_borrow_form,
                        yield_uses_borrow_slot, yield_result_representation, frame_result_cpp)
from ..signature import result_decl
from ...type_def_registry import ParamPassing, has_view_param_form
from ...typesys import (
    AnyType,
    ConcreteFrameType,
    OptionalType,
    OwnType,
    RecursiveAliasInstanceType,
    TpyType,
    TypeParamRef,
    TupleType,
    UnionType,
    VoidType,
    param_takes_ownership,
    unwrap_optional_own,
    unwrap_readonly,
    unwrap_ref_type,
    unwrap_send_sync,
)
from ...codegen_cpp.forms import is_plain_nonvalue
from ...typesys import (
    holds_borrowing_view,
    classify_result_representation,
    is_readonly_result_type,
    Representation,
    ResultPosition,
    ResultRepresentation,
    ReturnPassing,
    return_representation,
)
from ..source import (UNBOUND, BindingForm, BindingRepr, NameFacts, TraitAbi,
                      slot_key)
from ..nodes import (THIRAssign, THIRCallableSignature, THIRErrorReturnBind, THIRFormConvert,
                     THIRLambda, THIRNarrowedRead, THIRNestedDef, THIRNode,
                     THIRPtrLocalRebind, THIRRebindSlot,
                     THIRSelf, THIRStmt, THIRStmtSeq, THIRTupleElemTarget,
                     THIRTupleUnpack, THIRUnionExtraction, THIRUnionLayout,
                     THIRWalrus)
from .frame_seat import EMPTY_PLAN, BoundScope, Hand, KeepPlan, plan_keeps
from ..param_contract import Materializer, ParamContract, PointerKind
from ..nodes import iter_children
from .captures import CaptureSites
from .predicates import (
    _callable_value,
    _resolved_bytes_value,
    _resolved_str_value,
    _span_value,
    _range_object_value,
    _eligible_char,
    _eligible_enum,
    _eligible_ptr_value,
    _eligible_scalar,
    _optional_ptr_borrow,
    _record_class_binding,
    _own_viewfam_param,
    _value_opt_scalar,
    _storage_copy_value,
    _value_opt_owned_view,
    _value_tuple,
    _value_tuple_element_ok,
    record_like,
)

if TYPE_CHECKING:
    from ..nodes import HoistDecl, THIRExpr, THIRParam
    from .expressions import RootPlacement


class _ExprResultUse(Enum):
    VALUE = auto()
    DISCARD = auto()
    CONDITION = auto()
    TRUTHY = auto()
    STORAGE = auto()
    BORROW_BIND = auto()
    ITERABLE = auto()
    RECEIVER = auto()
    # ERASED/BORROWED await operand: the resumable skeleton immediately
    # moves/points the result into the sub-future slot (emplace(std::move..)
    # / &(..)), so a record-family result renders bare -- no value slot.
    SUSPEND = auto()
    # An `Own[...]` by-value ARG slot consuming a same-typed owning call
    # rvalue whole -- the prvalue moves through the `&&` slot bare
    # (`describe(pick(True))` for a union payload, `poll_ready(
    # sock._accept_nonblocking())` for a tuple one). Never threaded at
    # decl/return sinks (their slots gate separately).
    OWN_SLOT = auto()
    # A user-record `__setitem__` TARGET (`l[0] = z`): the checked write
    # emits the receiver and the index and never reads the element, so the
    # result shape is vacuous -- an F1-record element admits here where a
    # READ of it is the borrow-form seam and keeps rejecting.
    SETITEM_TARGET = auto()


class _RecordCtorUse(Enum):
    DIRECT = auto()
    NESTED_ARG = auto()
    RECORD_TEMP = auto()


class FrameLocalClass(Enum):
    """What a hoisted frame local is, from its layout kind and type
    (`frame_local_class`): the frame setup builds its write / bind families
    from it and the binding table its records."""
    PLAIN = auto()              # a bare field the sync rows read and write
    VALUE_OPT_RECORD = auto()   # `std::optional<Record>` value field
    VALUE_TUPLE = auto()        # bare `std::tuple<...>` value field
    OPT_TUPLE_HOLDER = auto()   # `__for_tup_*` storage-optional holder
    CORO_HANDLE = auto()        # concrete coroutine handle, a frame slot
    ERASED_HANDLE = auto()      # `unique_ptr<P>` erased handle
    LOOP_PTR = auto()           # pointer-form loop variable
    UNPACK_PTR = auto()         # pointer-form unpack target
    ALIAS_PTR = auto()          # statement-level `T*` alias
    MIXED_TUPLE_SLOT = auto()   # owning slot of a mixed tuple
    SOURCE_FORM_SLOT = auto()   # slot whose payload the source picks
    OPT_PTR = auto()            # pointer-repr Optional local
    REBIND_PTR = auto()         # `T*` over per-site rebind storage
    ONESHOT_SLOT = auto()       # one-shot `__await_lift_*` tuple holder
    OWNING_TUPLE_SLOT = auto()  # owning tuple frame slot
    BORROW_TUPLE = auto()       # borrow-form tuple field
    FRAME_SLOT = auto()         # `frame_slot<T>` owning slot

    @property
    def is_frame_slot(self) -> bool:
        return self in _FRAME_SLOT_CLASSES


# The classes whose field is a `tpy::frame_slot<T>`: reads deref the slot,
# writes emplace.
_FRAME_SLOT_CLASSES = frozenset({
    FrameLocalClass.CORO_HANDLE, FrameLocalClass.MIXED_TUPLE_SLOT,
    FrameLocalClass.SOURCE_FORM_SLOT, FrameLocalClass.ONESHOT_SLOT,
    FrameLocalClass.OWNING_TUPLE_SLOT, FrameLocalClass.FRAME_SLOT})


# The classes whose field is assigned plainly (`name = expr;`): every
# family whose WRITE render differs is out. A frame's parameters are PLAIN.
_PLAIN_FRAME_CLASSES = frozenset({
    FrameLocalClass.PLAIN, FrameLocalClass.VALUE_OPT_RECORD,
    FrameLocalClass.VALUE_TUPLE, FrameLocalClass.OPT_TUPLE_HOLDER})

class ValueOptKind(Enum):
    """The value-repr `std::optional<T>` LOCAL binding families -- one
    kind-tagged registration where three parallel sets used to live. The
    kinds differ only in the narrowed-deref FORM verdict (a binding record's
    `value_opt`)."""
    SCALAR = auto()
    VIEW = auto()
    RECORD = auto()


class SinkPos(Enum):
    """WHERE a lowered expression lands -- the POSITION half of the use
    channel. One member per SINK, not per lowering arm: the arms that fill
    one sink share its member and name the verdict they want through
    `forms=`, so a consumer reading `pos` learns what the sink IS rather
    than which arm happened to build the use."""
    UNSPECIFIED = auto()
    # A local binding's init or reseat, in every form the classifier gives
    # it -- value, storage, borrow, pointer slot, borrow tuple, coro frame.
    LOCAL_DECL = auto()
    # One argument at its param slot, the `__tmp_N` arg-temp inits and the
    # `copy()` sources included.
    CALL_ARG = auto()
    # The V parameter of a checked element write (`d[k] = v`).
    SETITEM_VALUE = auto()
    # The receiver of a member read, a method call or a subscript.
    RECEIVER = auto()
    # An element slot of an `Own[tuple]` container.
    TUPLE_ELEM = auto()
    # A function's return slot.
    RETURN = auto()
    # Either arm of a select: a ternary's, or an operand of a reference
    # and/or, which aliases the chosen object.
    IF_EXPR_ARM = auto()
    # An element slot of a container or tuple literal.
    CONTAINER_ELEM = auto()
    # A record field's write slot.
    FIELD_WRITE = auto()
    # A field's ctor member-init slot, which direct-initializes.
    MIL_INIT = auto()
    # A module-init global's slot write.
    GLOBAL_SLOT_WRITE = auto()
    # The `auto __tup_N = <expr>;` capture a tuple unpack binds through.
    UNPACK_SOURCE = auto()
    # An operand of a binop, a comparison or a value select.
    OPERAND = auto()
    # `(m = pick(nodes, i))` -- a walrus target's source.
    WALRUS_TARGET = auto()
    # A resumable frame's slot write.
    FRAME_SLOT_WRITE = auto()
    # An argument of a `print` statement, raw or under a printer wrap.
    PRINT_ARG = auto()
    # `f"{h.pair}"` -- one interpolation, under its to_str wrap.
    FSTRING_INTERP = auto()
    # `match p.choose(d):` -- the union-switch subject.
    MATCH_SUBJECT = auto()
    # `if xs:` -- a truthiness operand, in every mode.
    TRUTHINESS_OPERAND = auto()
    # `(*e).__raise__()` -- the receiver of a raise.
    RAISE_OPERAND = auto()
    # `&(*q)` -- the inner of a coercion that pre-derefs its source.
    COERCE_INNER = auto()
    # `with open(path, mode) as f` -- the manager slot, sync or emplaced
    # into a resumable frame's `__with_ctx_N`.
    WITH_MANAGER = auto()
    # `for x in <it>:` / `[x for x in <it>]` -- the ITERABLE a loop captures,
    # one member for both routes (sync for-each and resumable frame) and for
    # the comprehension family: what the capture must be able to hold is the
    # same question at all of them.
    ITER_SOURCE = auto()


class CallArgKind(Enum):
    """WHICH argument loop is filling a CALL_ARG sink. The callee's shape,
    not the sink's -- a second axis beside `SinkPos`, because the same
    param slot routes differently for a generic callee than a concrete one.
    The remaining kinds (free / method / method-stub / ctor / marker /
    protocol) are still spelled as booleans on the arg lowerer."""
    UNSPECIFIED = auto()
    # A substituted param slot of a GENERIC callee, where the concrete
    # position's routing does not hold.
    GENERIC = auto()


class SinkForm(Enum):
    """WHAT render the sink admits -- the FORM half of the use channel.
    A form recurs across positions (the ptr-Optional pass-through lands at
    twelve of them), which is why the channel is a pair: a flat sink-kind
    enum would need one member per position x form."""
    # A tuple-valued result the sink consumes WHOLE -- the
    # `auto __tup_N = <expr>;` unpack capture, an owning slot's emplace, a
    # matching tuple param. Includes the shapes no ordinary value sink
    # takes: an `Own[F1-record]`-element tuple call result
    # (`_owned_tuple_call_ret`) and a value-tuple class constant.
    TUPLE_SOURCE = auto()
    # A generator / async-def FACTORY call (`g = gen(n)`,
    # `asyncio.run(main_coro())`'s inner call), whose concrete frame is
    # consumed whole by a frame slot or the heap adapter -- never by a
    # typed value slot.
    FRAME_FACTORY = auto()
    # A @native record-returning free call into the `__ctx_N` manager slot
    # (`with open(path, mode) as f`), whatever native symbol the overload
    # resolves to.
    CTX_MANAGER = auto()
    # A stored lvalue an owning sink's copy-assign takes whole: a
    # borrow-returning record source (`h.p = identity(pt);`, and its
    # container sibling `self.mirror = h.peek();`, whose copy sema warns),
    # a field read and a container element of a record, Optional, union or
    # tuple. A decl binds REF_ALIAS off the same result, so decl sinks keep
    # rejecting.
    RECORD_COPY = auto()
    # A `T&`-returning call rendered BARE (`return get_first(items);`):
    # nothing binds off it, so the REF_ALIAS frontier does not arise.
    BORROW_RET_PASSTHROUGH = auto()
    # The same `T&` composing transiently under a member read
    # (`ret_param_ref(shared).n` -- the temp lives to the end of the full
    # expression; nothing binds).
    FIELD_RECV_BORROW = auto()
    # A BORROW-returning ptr-repr Optional result landing BARE: it already
    # IS the `T*` the slot or binding holds (`g = find(xs, k);`,
    # `Point* r1 = get_or_none(true, p);`). Every other consumer of such a
    # result materializes a slot or lifts through `optional_to_ptr`.
    PTR_OPT_PASSTHROUGH = auto()
    # The same result lifted by the sink through `ptr_to_optional`
    # (`h.value = find_point(pts, 1);`) instead of landing bare -- one
    # verdict cannot stand for both renders.
    PTR_OPT_LIFT = auto()
    # A ptr-variant union result the sink consumes whole through the
    # `union_convert` (deref) lift (`z.pet = identity(new_pet);`).
    UNION_VALUE_LIFT = auto()
    # A pointer-repr tuple result the sink binds WHOLE, with no form
    # conversion -- the `auto` decl off `pair_of(b)`, and the mixed
    # own+borrow call render (`std::tuple<Box, Box*>`) that already IS the
    # sink's shape. Every other consumer of such a result converts form.
    BTUPLE_SLOT = auto()
    # A `T&`-returning record call the sink takes the address of
    # (`p = &(get_item<Point>((*points), 0));`). A bare RECEIVER admission
    # would also open field reads off such calls (`shared(a).x`) -- the
    # REF_ALIAS place/loan frontier, design-stopped.
    ADDR_CALL = auto()
    # An ALWAYS_TRUE truthiness operand: the wrap renders it inside
    # `static_cast<void>(...)`, so the result is discarded exactly as at
    # statement position -- the same widened return set applies.
    TRUTHY_DISCARD = auto()
    # A pointer-local name read that fully derefs (`(*p)`), where the
    # default value use derefs only the always-indirect bindings. Resolved
    # in one place, `_name_read_deref`.
    INDIRECT_READ = auto()
    # A non-wrapper ptr-variant union result consumed whole by the
    # by-value dispatch local (`auto __match_subject_N = <call>;`). Every
    # other consumer of a union result converts or narrows.
    UNION_SUBJECT = auto()
    # A TRANSIENT consumer: it finishes inside the full expression and
    # binds or holds nothing past it. Every transient sink admits it and no
    # sink that BINDS or HOLDS does; a select's fresh operand may then be
    # emplaced into a hoisted slot (`_select_slot_admits`), which outlives
    # any temporary the consumer reads.
    TRANSIENT = auto()
    # A VALUE-tuple FIELD read consumed whole by a `tuple_to_str` wrap,
    # where storage and borrow form coincide and the bare member read IS
    # the render. Narrower than the BORROW_BIND result use, which also
    # unlocks the record / container / pointer-repr-tuple field legs.
    FIELD_VALUE_TUPLE = auto()
    # A record / container select (ternary or and/or) rendered as a C++
    # prvalue `?:` whatever its operands: a fresh operand is built into the
    # storage, an existing-object operand is COPIED (sema warns). Only a sink
    # whose own storage copies what it is handed anyway takes it: a ctor
    # member-init, an `Own[T]` argument, a `copy()` source, an owning async
    # return. A consumer that names the object (a binding, a receiver, a
    # reference parameter) keeps the lvalue render.
    SELECT_PRVALUE = auto()
    # The same prvalue `?:`, taken only when EVERY operand is fresh, at a
    # sink that direct-initializes owned storage but would alias an existing
    # object under CPython: a plain local decl, a pointer-local's rebind
    # slot, a frame slot write, an owning return, a nested select arm of a
    # prvalue select. The select lowering decides freshness
    # (`_select_prvalue_ok`); a select with an existing-object operand keeps
    # the sink's other forms.
    SELECT_FRESH_PRVALUE = auto()
    # A select whose fresh operand is emplaced into a slot hoisted before the
    # statement (`THIRSlotEmplace`), at a local binding that aliases it
    # single-assignment in the statement's own block -- a `T&` alias -- so
    # the slot lives exactly as long as the alias. The other admitted
    # consumers are the transient ones -- a slot outlives any temporary --
    # which need no row of their own.
    SELECT_SLOT = auto()
    # A slot that spells its C++ type off the source (`decltype((...))`: a
    # resumable frame's `for` source field), so a literal there renders a
    # value of a type of its own -- a str literal the view over its static
    # storage rather than the char array, which iterates its NUL too.
    SELF_TYPED = auto()


_NO_FORMS: frozenset[SinkForm] = frozenset()
# One immutable singleton per verdict: a sink's row and a site's `forms=`
# override name the same set, so neither allocates per construction.
_ONLY_TUPLE_SOURCE: frozenset[SinkForm] = frozenset({SinkForm.TUPLE_SOURCE})
_ONLY_BTUPLE_SLOT: frozenset[SinkForm] = frozenset({SinkForm.BTUPLE_SLOT})
_ONLY_INDIRECT_READ: frozenset[SinkForm] = frozenset({SinkForm.INDIRECT_READ})
_ONLY_FRAME_FACTORY: frozenset[SinkForm] = frozenset({SinkForm.FRAME_FACTORY})
_ONLY_CTX_MANAGER: frozenset[SinkForm] = frozenset({SinkForm.CTX_MANAGER})
_ONLY_PTR_OPT_PASSTHROUGH: frozenset[SinkForm] = frozenset(
    {SinkForm.PTR_OPT_PASSTHROUGH})
_ONLY_PTR_OPT_LIFT: frozenset[SinkForm] = frozenset({SinkForm.PTR_OPT_LIFT})
_ONLY_UNION_VALUE_LIFT: frozenset[SinkForm] = frozenset(
    {SinkForm.UNION_VALUE_LIFT})
_ONLY_RECORD_COPY: frozenset[SinkForm] = frozenset({SinkForm.RECORD_COPY})
_ONLY_BORROW_RET_PASSTHROUGH: frozenset[SinkForm] = frozenset(
    {SinkForm.BORROW_RET_PASSTHROUGH})
_ONLY_FIELD_RECV_BORROW: frozenset[SinkForm] = frozenset(
    {SinkForm.FIELD_RECV_BORROW})
_ONLY_ADDR_CALL: frozenset[SinkForm] = frozenset({SinkForm.ADDR_CALL})
_ONLY_SELECT_PRVALUE: frozenset[SinkForm] = frozenset(
    {SinkForm.SELECT_PRVALUE})
_ONLY_SELECT_FRESH_PRVALUE: frozenset[SinkForm] = frozenset(
    {SinkForm.SELECT_FRESH_PRVALUE})
_ONLY_SELECT_SLOT: frozenset[SinkForm] = frozenset({SinkForm.SELECT_SLOT})
_ONLY_SELF_TYPED: frozenset[SinkForm] = frozenset({SinkForm.SELF_TYPED})
_ONLY_UNION_SUBJECT: frozenset[SinkForm] = frozenset({SinkForm.UNION_SUBJECT})
_ONLY_TRUTHY_DISCARD: frozenset[SinkForm] = frozenset(
    {SinkForm.TRUTHY_DISCARD})
_ONLY_FIELD_VALUE_TUPLE: frozenset[SinkForm] = frozenset(
    {SinkForm.FIELD_VALUE_TUPLE})

# What each sink takes by DEFAULT -- the verdict most of its arms want. An
# arm that wants another passes `forms=`; where no verdict is more common
# the row is the plain arm's, the one the sink is named for. Total over
# SinkPos on purpose: a member added without a row is a KeyError at the
# first admission read, not a silent reject.
# A site that names its sink and passes no `forms=` inherits the row below.
# Before the pair an omitted flag REJECTED (the construct was named); now
# an omitted verdict renders whatever the row says, and several verdicts
# render BARE (a `T*` where the slot wanted `ptr_to_optional`). So a new
# site is checked against its slot, not against the row -- the per-sink
# derivation TODO.md schedules removes the hazard by deciding the verdict
# from the slot at the position. Of the two derived sinks, CALL_ARG's
# `INDIRECT_READ` is the one permissive default still inherited (at 9 sites),
# and it stays: a pointer-local NAME read derefing at an argument slot is
# what an argument POSITION is, not a property of any slot.
# The TRANSIENT verdict -- the consumer finishes inside the full expression.
# Spelled once and OR-ed into each transient row below (and into the `forms=`
# of the transient SITES whose sink's row is not theirs), so "does this
# position hold anything past the full expression" is one name rather than a
# property re-derived per consumer.
_ONLY_TRANSIENT: frozenset[SinkForm] = frozenset({SinkForm.TRANSIENT})
# The second half of the same TRANSIENT verdict: nothing binds off the read,
# so a `T&`-returning call also renders BARE here -- no address is taken of
# it, nothing copies it, and the reference outlives the expression it is read
# in. One name for the pair, because both answer "does this position hold
# anything past the full expression?" and a sink that answers no answers no to
# both. Spelled at the transient SITES whose sink's row is not theirs (a
# truthiness test, a membership haystack) exactly as `_ONLY_TRANSIENT` is.
_TRANSIENT_OK: frozenset[SinkForm] = _ONLY_TRANSIENT | frozenset(
    {SinkForm.BORROW_RET_PASSTHROUGH})

_POS_FORMS: dict[SinkPos, frozenset[SinkForm]] = {
    # NOT a sink: the row every site inherits when it names none. Binding
    # sites are among them, so it FAILS CLOSED for the transient verdict --
    # a transient read that wants it says so with `pos=`.
    SinkPos.UNSPECIFIED: _NO_FORMS,
    # Every LOCAL_DECL site derives its verdict through `_decl_slot_forms`,
    # so nothing inherits this row and an omitted `forms=` REJECTS again --
    # the default hazard the comment above names, closed for this sink. The
    # key stays: the table is total over SinkPos on purpose.
    SinkPos.LOCAL_DECL: _NO_FORMS,
    SinkPos.CALL_ARG: _ONLY_INDIRECT_READ,
    SinkPos.SETITEM_VALUE: _ONLY_TUPLE_SOURCE,
    SinkPos.RECEIVER: _ONLY_INDIRECT_READ | _ONLY_TRANSIENT,
    SinkPos.TUPLE_ELEM: _ONLY_TUPLE_SOURCE,
    SinkPos.RETURN: _ONLY_INDIRECT_READ,
    SinkPos.IF_EXPR_ARM: _ONLY_INDIRECT_READ,
    SinkPos.CONTAINER_ELEM: _ONLY_INDIRECT_READ,
    SinkPos.FIELD_WRITE: _ONLY_RECORD_COPY,
    SinkPos.MIL_INIT: _ONLY_TUPLE_SOURCE,
    SinkPos.GLOBAL_SLOT_WRITE: _ONLY_PTR_OPT_PASSTHROUGH,
    SinkPos.UNPACK_SOURCE: _ONLY_TUPLE_SOURCE,
    SinkPos.OPERAND: _TRANSIENT_OK,
    SinkPos.WALRUS_TARGET: _ONLY_TUPLE_SOURCE,
    SinkPos.FRAME_SLOT_WRITE: _ONLY_TUPLE_SOURCE,
    SinkPos.PRINT_ARG: _ONLY_PTR_OPT_PASSTHROUGH | _ONLY_TRANSIENT,
    SinkPos.FSTRING_INTERP: _ONLY_FIELD_VALUE_TUPLE | _ONLY_TRANSIENT,
    SinkPos.MATCH_SUBJECT: _ONLY_UNION_SUBJECT,
    SinkPos.TRUTHINESS_OPERAND: _ONLY_TRUTHY_DISCARD | _TRANSIENT_OK,
    SinkPos.RAISE_OPERAND: _ONLY_INDIRECT_READ | _ONLY_TRANSIENT,
    SinkPos.COERCE_INNER: _ONLY_INDIRECT_READ | _ONLY_TRANSIENT,
    SinkPos.WITH_MANAGER: _ONLY_CTX_MANAGER,
    # The capture outlives the setup statement, so the position is not
    # transient -- `_ONLY_TRANSIENT` is deliberately absent.
    SinkPos.ITER_SOURCE: _NO_FORMS,
}

def _slot_lift_forms(ptr_opt_slot: bool,
                     union_slot: bool) -> 'frozenset[SinkForm] | None':
    """Which lift a field-write slot admits, read off the SLOT's type: a
    pointer-repr Optional field lifts a borrowed `T*` through
    `ptr_to_optional`, a ptr-variant union field lifts through
    `union_convert` (deref), and a slot that is neither takes no lift. One sink
    position, three verdicts -- the type picks, not the position."""
    if ptr_opt_slot:
        return _ONLY_PTR_OPT_LIFT
    if union_slot:
        return _ONLY_UNION_VALUE_LIFT
    return _NO_FORMS


def _decl_slot_forms(slot: 'TpyType | None', analyzer, *,
                     whole_tuple_call: bool, from_call: bool,
                     ptr_local: bool) -> frozenset[SinkForm]:
    """Which forms a local DECL slot admits, read off the slot's type plus
    three facts the decl arm already holds -- whether the init is a call the
    sink consumes WHOLE, whether it is a call at all, and whether the name
    binds as a pointer:

      frame slot + from_call                    -> FRAME_FACTORY
      pointer slot (ptr-repr Optional, Ptr[T])  -> PTR_OPT_PASSTHROUGH
      tuple slot + whole_tuple_call             -> TUPLE_SOURCE
      borrow-form tuple slot + from_call        -> BTUPLE_SLOT
      plain non-value + ptr_local + from_call   -> BORROW_RET_PASSTHROUGH
      anything else                             -> no forms

    TUPLE_SOURCE is the one row the slot's SHAPE cannot decide: a tuple of
    OWNED tuples has no pointer-repr element, so the arm's own
    whole-consumption predicate enters as a boolean, exactly as
    `_slot_lift_forms` takes its two."""
    u = (unwrap_readonly(unwrap_ref_type(unwrap_send_sync(slot)))
         if slot is not None else None)
    if isinstance(u, OwnType):
        u = unwrap_readonly(u.wrapped)
    # FRAME_FACTORY names a FACTORY CALL's result, so the row asks for the
    # call as well as the frame slot.
    if isinstance(u, ConcreteFrameType) and from_call:
        return _ONLY_FRAME_FACTORY
    # A tuple slot is answered BEFORE the pointer row: an `Optional[tuple]`
    # of reference elements uses pointer repr (the inner is not a value
    # type), and the tuple rows -- not the bare `T*` pass -- are its
    # verdicts.
    tup = u if isinstance(u, TupleType) else None
    if tup is None and isinstance(u, OptionalType):
        opt_inner = unwrap_readonly(u.inner)
        tup = opt_inner if isinstance(opt_inner, TupleType) else None
    if tup is not None:
        if whole_tuple_call:
            return _ONLY_TUPLE_SOURCE
        if from_call and (tup.has_pointer_or_proxy_element()
                          or tup.has_ref_elements() or tup.is_mixed_own()):
            return _ONLY_BTUPLE_SLOT
        return _NO_FORMS
    if (pointer_repr_optional(u) is not None
            or _eligible_ptr_value(slot, analyzer)):
        return _ONLY_PTR_OPT_PASSTHROUGH
    if from_call and ptr_local and u is not None and is_plain_nonvalue(u):
        return _ONLY_BORROW_RET_PASSTHROUGH
    return _NO_FORMS


def _call_arg_forms(whole_tuple: bool, coro_factory: bool,
                    ptr_opt_pass: bool) -> frozenset[SinkForm]:
    """Which forms an ARGUMENT slot admits. Unlike the decl slot's, these
    three are (source, slot) PAIR facts the admitting arm has already
    tested -- a whole-tuple source at a matching tuple param, an async-def
    factory call at an erased or structural protocol param, a ptr-Optional
    argument whose face resolves to the bare pass -- so they enter as
    booleans and the helper owns only the CHOICE of set, the way the
    receiver's does.

    All three false is the sink's own row: a pointer-local NAME read fully
    derefs at an argument slot, which is what an argument position IS, not
    a property of any slot. So the row and this helper agree by
    construction. The three are mutually exclusive at the arms that test
    them -- each returns before the next is reached."""
    if whole_tuple:
        return _ONLY_TUPLE_SOURCE
    if coro_factory:
        return _ONLY_FRAME_FACTORY
    if ptr_opt_pass:
        return _ONLY_PTR_OPT_PASSTHROUGH
    return _ONLY_INDIRECT_READ


_PTR_OPT_AND_INDIRECT = frozenset({SinkForm.PTR_OPT_PASSTHROUGH,
                                   SinkForm.INDIRECT_READ})


def _recv_forms(opt_passthrough: bool, deref: bool) -> frozenset[SinkForm]:
    """Which forms a RECEIVER admits -- the object a read or a call is taken
    OF, at a method call, a field read or a subscript. A receiver has no
    slot, so unlike the decl and argument helpers both verdicts are facts
    about the receiver EXPRESSION and the callee: whether a checked
    receiver's `T*` result lands bare in deref_check, and whether a
    pointer-local NAME derefs (a template or native callee spells `(*x)`
    where a real member call spells `->`; a narrowed ptr-Optional name and a
    pointer-slot local read their deref the same way). The two are
    independent -- all four combinations occur -- so the position admits
    both.

    Every verdict carries `_ONLY_TRANSIENT`: a receiver is read inside
    the full expression whichever of the two facts holds."""
    if opt_passthrough:
        base = _PTR_OPT_AND_INDIRECT if deref else _ONLY_PTR_OPT_PASSTHROUGH
    else:
        base = _ONLY_INDIRECT_READ if deref else _NO_FORMS
    return base | _ONLY_TRANSIENT


class SlotLifetime(Enum):
    """What a slot obliges its source's storage to outlive -- the LIFETIME
    part of the slot contract (`slot_lifetime` decides it)."""
    # The slot owns what it is handed (builds, copies or moves it), or is
    # done with it inside the statement.
    NONE = auto()
    # The slot keeps pointing into its source's buffer after the statement
    # (a `StrView` / `BytesView` / `Span` field), so that buffer must outlive
    # it. A source that only lives as long as the OBJECT holding the slot is
    # a further obligation, the MIR's to track; it gets a member with its
    # first reader.
    OUTLIVES_STATEMENT = auto()
    # The slot hands its view out of the body (a result): the buffer it
    # points into must outlive the body's frame.
    OUTLIVES_FRAME = auto()
    # A call's parameter: bound for the call, so whatever it is handed
    # lives at least until the end of the full expression -- a prvalue a
    # `const T&` binds, a temporary a `T&` or a pointer is lent through.
    FULL_EXPRESSION = auto()
    # A rebound local's write of a fresh value: the value lands in storage
    # of the write's own, which the writer realizes (the plan's
    # `StorageRequest`), and the local points into that storage.
    REBIND_STORAGE = auto()


class SlotConstruct(Enum):
    """HOW the destination receives the value -- the construction mode.
    The same source renders differently per mode: a paren direct-init
    `f(v)` resolves the slot type's constructor overloads (an explicit
    `std::string(string_view)` fires, a bare brace can pick the size
    constructor), while an assignment `this->f = v` goes through
    `operator=`."""
    # A ctor member-init `f(v)`.
    DIRECT_INIT = auto()
    # A declaration's copy-initialization `T x = v`: no explicit
    # constructor takes the source (an owned buffer's from its view does
    # not), unlike `f(v)` or `x.emplace(v)`.
    COPY_INIT = auto()
    # `this->f = v` / `recv.f = v`.
    ASSIGN = auto()
    PASS = auto()
    RETURN = auto()


class SlotHolds(Enum):
    """What the slot holds, and so which conversions reach it -- the
    HOLDING part of the slot (`Slot.holds`)."""
    # Owned storage of the slot type: a record, a container, an Optional,
    # a union, a tuple, an open `T` -- a borrow converts into it, a movable
    # owned source moves in.
    OWNS = auto()
    # A plain value whose own construction / assignment takes the source
    # as it renders: a scalar, an enum, a `Ptr`, a callable, a span, a
    # value-repr Optional scalar, an owned str or bytes buffer.
    VALUE = auto()
    # A type-erased box (`Any`) the source's erasing coerce already built.
    ERASED = auto()
    # A slot no conversion is known for: only an owned value relocated whole
    # reaches it.
    RELOCATE = auto()
    # A borrow: `T&` bound once / `T*` reseatable -- a reference return, a
    # pointer-repr Optional / pointer-variant return.
    BORROWS = auto()
    POINTER = auto()
    # An open `T` whose instantiation decides by value or by reference
    # (`val_or_ref_t<T>`, `Representation.TRAIT`).
    TRAIT = auto()


class SlotPlacement(Enum):
    """Whether the region being lowered has a statement a hoisted
    declaration can precede (`_LowerCtx.placement_scope`).

    Two separate facts decide a temporary. The GRANT (`_ExprUse.allow_temps`)
    is the sink's: whether this position takes the temporary path at all,
    and it is all the admission rows read. The PLACEMENT is the region's:
    whether a statement exists to put the declaration before. It is a
    property of the whole region, not of one operand, so the scope carries
    it to every nested operand and to the rows that lower without passing
    through `_lower_expr`. Under NO_FLUSH_POINT, creating a node that
    hoists a declaration raises a `no_flush`-marked reject (`_hoisted`),
    which a member-init answers by demoting to the ctor body."""
    # The consumer sits in a statement: a hoisted decl lands before it.
    STATEMENT = auto()
    # A ctor member-init, a base-init argument or a lambda body: no
    # statement exists to host a decl.
    NO_FLUSH_POINT = auto()


class SlotClass(Enum):
    """What a slot's storage type IS, read once off the type by `slot_for`
    and carried on the slot (`Slot.cls`): it picks a field write's family
    and, where the slot holds the type's own storage, what it holds."""
    # A plain value whose construction / assignment takes the source as it
    # renders: a scalar, a char, an enum, a `Ptr`, a callable (or its
    # Optional), a span.
    PLAIN = auto()
    # A value-repr `Optional[scalar]`.
    VALUE_OPT = auto()
    # The str family's value (`str`, `StrView`, `String`).
    OWNED_STR = auto()
    # An owned bytes buffer: the bytes family member passed as a view of
    # its own storage (`has_view_param_form`).
    OWNED_BYTES = auto()
    # Owned storage a borrow converts into: a record or container, an
    # Optional over one (or over a type parameter, an owned str / bytes, a
    # value tuple), a recursive-alias wrapper, a stored union or tuple.
    STORAGE = auto()
    # A type-erased box (`Any`).
    ERASED = auto()
    # No family renders this slot.
    UNCLASSIFIED = auto()


class SlotPosition(Enum):
    """Where a slot sits, which decides how its type is represented there:
    a STORE (a field, a container or tuple element, an owning argument)
    holds the type's own storage; a RETURN hands it back as the body's
    signature publishes it; a PARAM holds it as the callee's signature
    passes it (a tuple each element in its passing form); a LOCAL holds it
    in the form its binding takes (`BindingForm`)."""
    STORE = auto()
    RETURN = auto()
    PARAM = auto()
    LOCAL = auto()


class TraitArg(NamedTuple):
    """The callee's declared generic `T | None` and the C++ template
    argument a call emits for its `T` (`Slot.trait_arg`)."""
    declared: TpyType
    targ_cpp: str


@dataclass(frozen=True, slots=True)
class Slot:
    """The place a value lands in -- everything `convert` may know about
    the DESTINATION, built by `slot_for`. Distinct from
    `_ExprUse.slot_target`, the type a LITERAL renders against, which can be
    another type (an `Optional[C]` field's literal renders against `C`) or
    none at all."""
    type: TpyType
    construct: SlotConstruct
    holds: SlotHolds = SlotHolds.OWNS
    # The const-ness the binding ASKS for (a `const T&` local, a readonly
    # parameter); a field asks for none.
    const: bool = False
    # Whether a temporary may be hoisted before the statement here -- the
    # REGION's grant (`_LowerCtx.placement`), carried as the answer. A
    # result that lends takes none (`_lends_result`).
    placement: SlotPlacement = SlotPlacement.STATEMENT
    lifetime: SlotLifetime = SlotLifetime.NONE
    # What the storage type is (None for a slot built by hand).
    cls: 'SlotClass | None' = None
    # How the position represents the value: its own storage, a distinct
    # view, a reference / pointer into storage held elsewhere, or a
    # template-dependent form.
    representation: Representation = Representation.STORAGE
    # The type as the destination declares it, `Own` / `Ref` / `readonly`
    # kept (`type` is its storage form).
    declared: 'TpyType | None' = None
    # A tuple slot's element slots, each derived from its declared element
    # before `storage_type` erases `Own` / `Ref`.
    elems: 'tuple[Slot, ...] | None' = None
    # The tuple's elements are held as a result hands them back -- its
    # borrow form, spelled `to_cpp_return` -- rather than as storage.
    elements_by_result: bool = False
    # The template a TRAIT slot spells its open `T` through.
    trait: 'TraitAbi | None' = None
    # A result its C++ `return` takes directly: an id-expression naming
    # an object of the body moves there implicitly. Not a result staged
    # into a temporary first (a finally / `with` body).
    implicit_move: bool = False
    # Who materializes a parameter's copy (`ParamContract.materializes`):
    # CALLER -- an owned parameter whose copy of an existing object is the
    # caller's (a `T&&` binds no lvalue; the copy is held before the call so
    # it runs before sibling arguments); CALLEE -- a binding's value-type
    # payload, which its C++ takes by value and binds itself; DEDUCED --
    # a protocol parameter whose type C++ deduces from the argument, handed a
    # prvalue where its concrete twin holds a value.
    materializer: 'Materializer | None' = None
    # The compound statement whose head passes the argument keeps it until
    # the statement ends (sema's `keep_head_arguments`): what the
    # parameter binds of a fresh value -- the value itself, the owner a view
    # is built over, what the call builds from the argument -- is held in
    # storage the statement's scope declares, not a temporary of the full
    # expression. Retention only: how the parameter binds is `lifetime`'s.
    retained: bool = False
    # The parameter binds an rvalue only (`T&&`): a generator's or
    # coroutine's owned one (`ParamContract.frame_captured`), which the frame
    # constructor an `await` or a default builds takes that way.
    rvalue_only: bool = False
    # An argument slot of sema's `OPEN_SAME_T` class
    # (`SemanticContext.open_same_t_args`), the body's own open `T` the
    # callee parameter is at: borrowed at `T = P`, owned at `T = Own[P]`.
    open_same_t: 'TpyType | None' = None
    # A call's parameter its callee declares a generic `T | None`, where
    # the template argument this call emits for `T` makes the parameter
    # differ from the twin's `X | None`: the declaration and that argument,
    # which the parameter's None is spelled at (`trait_none`). Independent
    # of `trait`, which says how the slot HOLDS a value (a substituted
    # pointer-repr payload holds a pointer, `trait` None); `trait_arg` only
    # names the callee's parameter type for the None the call passes.
    trait_arg: 'TraitArg | None' = None
    # The C++ type the destination is declared with, as its printer spells
    # it, where a None built at it must name it: a body's result
    # (`typesys.result_decl`). None where the slot's form spells it.
    decl_cpp: 'str | None' = field(default=None, compare=False)
    # A storage slot -- a yielded element held as `std::optional<storage_t<T>>`
    # at every `T` -- whose None a statement writes disengages it in place;
    # a None operand inside an expression still takes `decl_cpp`.
    none_in_place: bool = field(default=False, compare=False)
    # The slot is a union's member, whose storage the union holds: a borrow
    # converts into it, as into any part of a union or Optional.
    union_part: bool = False
    # The place receiving the value (`landings.Boundary`), whose recorded
    # union members (`landing`, by element path) say which member a
    # non-union value lands in; `path` is this slot's element path in the
    # value the boundary receives. Not part of the slot's identity: two
    # slots of one shape compare equal wherever they sit.
    boundary: 'Boundary | None' = field(default=None, compare=False)
    landing: 'Mapping[ElemPath, TpyType] | None' = field(default=None,
                                                         compare=False)
    path: 'ElemPath' = field(default=(), compare=False)

    def union_member(self, path: 'ElemPath' = ()) -> 'TpyType | None':
        """The member sema landed the value (its element at `path`) in,
        None where no committing check recorded one."""
        if self.landing is None:
            return None
        return self.landing.get(self.path + path)

    def carries_landing(self) -> bool:
        """Whether sema recorded a member for the value at this slot's own
        path -- a route fact, so the member itself is not read here."""
        return self.landing is not None and any(
            p == self.path for p in self.landing)


def at_boundary(slot: 'Slot | None', analyzer,
                boundary: 'Boundary | None') -> 'Slot | None':
    """`slot` as the slot of `boundary`, its recorded landing attached --
    to its element slots too, each at its element path."""
    if slot is None or boundary is None:
        return slot
    landing = lookup_landing(analyzer.ctx.union_landings, boundary)
    return _with_landing(slot, boundary, landing, ())


def at_landing_of(slot: Slot, outer: Slot) -> Slot:
    """`slot` -- a part of `outer`'s value, a union member's -- at
    `outer`'s boundary and element path: its element slots read the
    members recorded for their own paths."""
    if outer.boundary is None:
        return slot
    return _with_landing(slot, outer.boundary, outer.landing, outer.path)


def _with_landing(slot: Slot, boundary: 'Boundary',
                  landing: 'Mapping[ElemPath, TpyType] | None',
                  path: 'ElemPath') -> Slot:
    elems = slot.elems
    if elems is not None:
        elems = tuple(_with_landing(e, boundary, landing, path + (i,))
                      for i, e in enumerate(elems))
    return replace(slot, boundary=boundary, landing=landing, path=path,
                   elems=elems)


def lends_elements(slot: Slot) -> bool:
    """A result tuple (or its Optional) handing an element back as a
    borrow -- a reference element as its pointer: the tuple's borrow form,
    which binds what its source names."""
    return slot.elems is not None and any(
        e.holds in (SlotHolds.BORROWS, SlotHolds.POINTER)
        for e in slot.elems)


def storage_type(t: 'TpyType | None') -> 'TpyType | None':
    """A type as a storage slot sees it: the transparent wrappers and `Own`
    peeled, also under an Optional (`Own[T] | None` stores the same
    `std::optional<T>` a `T | None` field holds) and on tuple elements."""
    if t is None:
        return None
    t = _own_peeled(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t))))
    if isinstance(t, TupleType):
        elems = tuple(_own_peeled(unwrap_readonly(e)) for e in t.element_types)
        if any(n is not unwrap_readonly(e)
               for n, e in zip(elems, t.element_types)):
            t = replace(t, element_types=elems)
    return t


def _own_peeled(t: 'TpyType') -> 'TpyType':
    """`t` with its `Own` peeled, under an Optional too."""
    if isinstance(t, OwnType):
        return unwrap_readonly(t.wrapped)
    if isinstance(t, OptionalType):
        own = unwrap_optional_own(t)
        if own is not None:
            return replace(t, inner=unwrap_readonly(own.wrapped))
    return t


def slot_lifetime(slot: 'TpyType | None',
                  position: 'SlotPosition | None' = None) -> SlotLifetime:
    """The lifetime a slot of this type obliges its source to
    (`holds_borrowing_view`): a result's view outlives the frame."""
    if not holds_borrowing_view(slot):
        return SlotLifetime.NONE
    return (SlotLifetime.OUTLIVES_FRAME if position is SlotPosition.RETURN
            else SlotLifetime.OUTLIVES_STATEMENT)


@dataclass(frozen=True, slots=True)
class _ExprUse:
    """How the immediate consumer will use one lowered expression result.

    A use names its SINK -- one of the `SinkPos` members -- and the FORM
    verdict it wants there. The sink's default verdict is its `_POS_FORMS`
    row, so most uses name only the sink; `forms=` at a site is a verdict
    the sink's row does not carry, and the number of sites needing one
    measures how much of the verdict the sink cannot yet derive from its
    own slot type. A new sink is a new member with a default row, never a
    new boolean beside the pair.

    Beside the pair, a use carries the SLOT CONTRACT -- what the slot
    asks of its source, decided from the slot, never from the source's
    spelling. Three separate parts:

      * DESTINATION (`dest`): the place the value lands in (`Slot`). None
        where the site has not stated it yet.
      * LIFETIME (`lifetime`): what the source's storage must outlive
        (`slot_lifetime`).
      * GRANT (`allow_temps`): whether this expression may take the
        temporary path; it applies only to the expression passed to
        `_lower_expr`. Whether a statement exists to host the temporary
        is the region's placement, not the use's (see `SlotPlacement`).

    What the SOURCE brings (last use, movability, form) rides on the
    lowered node, not here. `pos` stays the name diagnostics use.
    """
    result: _ExprResultUse = _ExprResultUse.VALUE
    allow_temps: bool = False
    record_ctor: _RecordCtorUse = _RecordCtorUse.DIRECT
    # WHERE this expression lands. UNSPECIFIED by default because `use` is
    # not propagated into subexpressions: a real sink as the default would
    # ride the recursive `_lower_expr` calls into deeper sinks that are
    # not it.
    pos: SinkPos = SinkPos.UNSPECIFIED
    # The verdict this site wants, when it is not the sink's default row --
    # a ptr-Optional field write lifts through `ptr_to_optional` and a
    # union one through `union_convert` (deref), and both are the same sink, so
    # the SLOT TYPE and not the sink picks. None takes the sink's row.
    forms: 'frozenset[SinkForm] | None' = None
    # The SLOT this expression renders into -- the annotated decl / param /
    # element / return type. A char slot spells `'x'`, a float32 one the `f`
    # suffix, a fixed-int one the checked operator template; a both-literal
    # sub-binop renders the FULL operator there rather than folding, which
    # is why the resolved-binop operand and fixed-int arg slots name it even
    # though their own render is retyped afterwards. None is TARGET-LESS
    # (print args, compare operands, user-record method args).
    slot_target: 'TpyType | None' = None
    dest: 'Slot | None' = None
    lifetime: SlotLifetime = SlotLifetime.NONE
    # Whether this position's container-literal render may take the
    # reserve+emplace helpers for a copying lift alone (one copy less than
    # the brace-init): False where that render is unwitnessed, which keeps
    # the brace-init's extra copy
    # (BUGS.md#list-literal-owned-elem-initializer-copy).
    copy_lift_make: bool = True

    def admits(self, form: SinkForm) -> bool:
        """Whether this sink admits `form`. The one spelling every
        admission ladder reads, so no consumer has to know where a verdict
        is stored -- nor re-derive it from the sink's shape."""
        forms = self.forms
        return form in (_POS_FORMS[self.pos] if forms is None else forms)

    @property
    def receiver(self) -> bool:
        """The object a member is taken of: a member call's receiver
        position names it by its sink, a field read by its result use."""
        return (self.pos is SinkPos.RECEIVER
                or self.result is _ExprResultUse.RECEIVER)


def opt_callable_slot(t: 'TpyType | None') -> bool:
    """An `Optional[Callable]` slot (`std::optional<std::function>` by
    value): its operator= absorbs the bare callable-name render a plain
    Callable slot takes."""
    u = (unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
         if t is not None else None)
    return (isinstance(u, OptionalType)
            and _callable_value(unwrap_readonly(u.inner)))


def _slot_class(t: 'TpyType | None', analyzer) -> SlotClass:
    """What a slot's storage type is (`SlotClass`)."""
    if t is None:
        return SlotClass.UNCLASSIFIED
    if (_eligible_scalar(t) or _eligible_char(t)
            or _eligible_enum(t, analyzer) is not None
            or _eligible_ptr_value(t, analyzer)
            or _callable_value(t) or opt_callable_slot(t) or _span_value(t)
            or _range_object_value(t)):
        return SlotClass.PLAIN
    if _value_opt_scalar(t, analyzer) is not None:
        return SlotClass.VALUE_OPT
    if _resolved_str_value(t, analyzer) is not None:
        return SlotClass.OWNED_STR
    b = _resolved_bytes_value(t, analyzer)
    if b is not None and has_view_param_form(b):
        return SlotClass.OWNED_BYTES
    if isinstance(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t))),
                  AnyType):
        return SlotClass.ERASED
    if record_like(t, analyzer):
        return SlotClass.STORAGE
    if isinstance(t, OptionalType):
        inner = unwrap_readonly(t.inner)
        if (record_like(inner, analyzer)
                or t.uses_generic_param_trait()
                or _value_opt_owned_view(t, analyzer) is not None
                or _value_tuple(inner, analyzer) is not None):
            return SlotClass.STORAGE
    if (isinstance(t, RecursiveAliasInstanceType)
            or _storage_copy_value(t, analyzer)):
        return SlotClass.STORAGE
    return SlotClass.UNCLASSIFIED


# What a slot holding its type's own storage holds, by class.
_STORED_HOLDS = {
    SlotClass.PLAIN: SlotHolds.VALUE,
    SlotClass.VALUE_OPT: SlotHolds.VALUE,
    SlotClass.OWNED_STR: SlotHolds.VALUE,
    SlotClass.OWNED_BYTES: SlotHolds.VALUE,
    SlotClass.STORAGE: SlotHolds.OWNS,
    SlotClass.ERASED: SlotHolds.ERASED,
}


def _parts_classified(t: TpyType, analyzer) -> bool:
    """Whether every part of a tuple or an Optional (its elements, its
    inner) has a C++ layout the element rows render: a class of its own
    (a plain value only where a value tuple holds one), an open `T`, or
    parts that do."""
    u = storage_type(t)
    if isinstance(u, OptionalType):
        parts: tuple = (u.inner,)
    elif isinstance(u, TupleType):
        parts = u.element_types
    else:
        return False

    def renders(p: TpyType) -> bool:
        if (isinstance(u, TupleType)
                and return_representation(p) is Representation.VIEW):
            # A tuple's view element has no row: the tuple's literal would
            # build an owning temporary for it.
            return False
        cls = _slot_class(p, analyzer)
        if cls is SlotClass.PLAIN:
            return _value_tuple_element_ok(p, analyzer)
        return (cls is not SlotClass.UNCLASSIFIED
                or isinstance(p, TypeParamRef)
                or _parts_classified(p, analyzer))
    return all(renders(storage_type(e)) for e in parts)


def _slot_holds(declared: TpyType, st: TpyType, cls: SlotClass,
                rep: 'Representation | None', construct: SlotConstruct,
                getter: bool, analyzer, *,
                position: 'SlotPosition | None' = None,
                form: 'BindingForm | None' = None,
                element: bool = False, stored: bool = False) -> SlotHolds:
    """What a slot holds, from its class and how the position represents
    the value: a reference or a pointer into storage held elsewhere, an
    open `T` the instantiation decides, or the type's own storage -- or,
    for a property getter of a pointer-repr shape, the field's storage by
    reference (`storage_reference_result`). A local's binding form
    (`form`) that holds a pointer holds one whatever the type. A tuple
    `element` holds a reference as its pointer in the tuple's borrow form,
    and an open `T` inline where the tuple is `stored`."""
    if getter:
        return SlotHolds.BORROWS
    if form in (BindingForm.POINTER, BindingForm.POINTER_UNION):
        return SlotHolds.POINTER
    if form is BindingForm.STORAGE_OPT:
        # The local binds the storage Optional it reads by reference
        # (`auto&`), as a getter's storage reference does.
        return SlotHolds.BORROWS
    bare = unwrap_readonly(unwrap_send_sync(declared))
    if rep is Representation.TRAIT:
        if not isinstance(bare, OwnType):
            return SlotHolds.TRAIT
        # An owned open `T` instantiated at a value type is that value
        # (`own_param_t<T>`), built by its own copy-initialization.
        return (SlotHolds.VALUE
                if st.is_value_type() and not contains_type_param(st)
                else SlotHolds.OWNS)
    if rep is Representation.REFERENCE:
        u = unwrap_ref_type(bare)
        return (SlotHolds.POINTER
                if (element and not stored)
                or (isinstance(u, OptionalType) and u.uses_pointer_repr())
                or union_borrow_form(u) is not None else SlotHolds.BORROWS)
    if rep is Representation.VIEW:
        return SlotHolds.VALUE
    if cls is SlotClass.UNCLASSIFIED:
        if position is SlotPosition.LOCAL or (
                construct in (SlotConstruct.RETURN, SlotConstruct.PASS)
                and (not st.is_value_type()
                     or _parts_classified(st, analyzer))):
            # A result, a parameter or a local is built by its own
            # copy-initialization (a local reseated by its own assignment)
            # whatever the type: a value type's -- a result's or a
            # parameter's tuple or Optional whose parts each have a class,
            # any local's -- takes the source as it renders.
            return SlotHolds.VALUE if st.is_value_type() else SlotHolds.OWNS
        if (construct is SlotConstruct.PASS and not element
                and st.is_value_type()
                and not isinstance(storage_type(st), TupleType)):
            # A parameter of any other value type (a view, a value
            # record) is copy-initialized from its argument as it renders.
            return SlotHolds.VALUE
        if ((element and stored) or position is SlotPosition.STORE) and (
                isinstance(unwrap_readonly(st), TypeParamRef)):
            # A tuple holds an open `T` element inline, and a container
            # element or a field holds one, as its own storage.
            return SlotHolds.OWNS
        if isinstance(unwrap_readonly(st), TypeParamRef) and st.is_value_type():
            # A value-bounded open `T` is a value at every instantiation:
            # copy-initialized as the scalar it is at each.
            return SlotHolds.VALUE
        # No conversion is known: only an owned value relocated whole
        # reaches the slot (BUGS.md#field-view-escape-needs-place keeps the
        # view-family receivers out of the families that would).
        return SlotHolds.RELOCATE
    return _STORED_HOLDS[cls]


# The local forms holding a tuple as a result hands it back: each element
# in its borrow form, a reference as its pointer.
_BORROW_TUPLE_FORMS = frozenset({BindingForm.BORROW_TUPLE,
                                 BindingForm.OPT_BORROW_TUPLE})

# How a local of each form represents its value; a tuple in borrow form
# as a parameter of its type holds it.
_LOCAL_REPRESENTATION = {
    BindingForm.VALUE: Representation.STORAGE,
    BindingForm.VALUE_OPT: Representation.STORAGE,
    BindingForm.OWNED_SLOT: Representation.STORAGE,
    BindingForm.STORAGE_TUPLE: Representation.STORAGE,
    BindingForm.REFERENCE: Representation.REFERENCE,
    BindingForm.POINTER: Representation.REFERENCE,
    BindingForm.POINTER_UNION: Representation.REFERENCE,
    # The storage Optional itself, which the local refers to in place (a
    # comprehension clause's pointer-repr Optional element).
    BindingForm.STORAGE_OPT: Representation.STORAGE,
}


def _built_slot(declared: TpyType, st: TpyType,
                rep: 'Representation | None', position: SlotPosition,
                construct: SlotConstruct, analyzer, *,
                placement: SlotPlacement = SlotPlacement.STATEMENT,
                const: bool = False, getter: bool = False,
                element: bool = False, stored: bool = False,
                implicit_move: bool = False,
                trait: 'TraitAbi | None' = None,
                form: 'BindingForm | None' = None) -> Slot:
    # `stored`: an element of a tuple the result holds as its own storage
    # (an owned result's, at any depth), not handed back as a result.
    cls = _slot_class(st, analyzer)
    holds = _slot_holds(declared, st, cls, rep, construct, getter, analyzer,
                        position=position, form=form, element=element,
                        stored=stored)
    tup = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(declared)))
    owned = isinstance(tup, OwnType)
    if owned:
        tup = unwrap_readonly(tup.wrapped)
    if isinstance(tup, OptionalType):
        # An Optional's payload: the tuple it holds has the element slots.
        tup = unwrap_readonly(tup.inner)
    elems = None
    by_result = False
    if isinstance(tup, TupleType):
        # A result tuple hands each element back as that element's own
        # result would (a reference as a pointer); an owned or stored one
        # holds every element's storage.
        by_result = ((position in (SlotPosition.RETURN, SlotPosition.PARAM)
                      or form in _BORROW_TUPLE_FORMS)
                     and not owned and not stored)
        # An element of a const tuple is const, and the borrow form holds a
        # union element as the const pointer variant whatever the tuple's.
        elems = tuple(
            _built_slot(e, storage_type(e),
                        return_representation(e) if by_result
                        else Representation.STORAGE,
                        position, construct, analyzer, placement=placement,
                        const=const or (by_result and union_borrow_form(
                            storage_type(e)) is not None),
                        element=True, stored=not by_result,
                        form=form if by_result else None)
            for e in tup.element_types)
    # A tuple element holds its open `T` by value or by pointer.
    if holds is not SlotHolds.TRAIT:
        trait = None
    elif trait is None:
        trait = (TraitAbi.OPT_VAL_OR_PTR if generic_opt_trait_type(st) is not None
                 else TraitAbi.VAL_OR_PTR if element else TraitAbi.VAL_OR_REF)
    if (construct is SlotConstruct.RETURN and not element
            and _lends_result(holds, elems)):
        placement = SlotPlacement.NO_FLUSH_POINT
    return Slot(st, construct, holds=holds, const=const,
                placement=placement,
                lifetime=slot_lifetime(declared, position),
                cls=cls, representation=rep or Representation.STORAGE,
                declared=declared, elems=elems, trait=trait,
                implicit_move=implicit_move, elements_by_result=by_result)


def _lends_result(holds: SlotHolds, elems: 'tuple[Slot, ...] | None'
                  ) -> bool:
    """A result handing back a borrow, whole or per element: what it points
    into must outlive the body, so no temporary hoisted for it may host its
    source."""
    return (holds in (SlotHolds.BORROWS, SlotHolds.POINTER)
            or (elems is not None
                and any(e.holds in (SlotHolds.BORROWS, SlotHolds.POINTER)
                        for e in elems)))


def result_hosts_temps(slot: Slot, lc: '_LowerCtx') -> bool:
    """Whether a result's source may take a hoisted temporary: its region
    hosts one and the slot does not lend."""
    return lc.may_hoist and slot.placement is SlotPlacement.STATEMENT


def slot_for(t: 'TpyType | None', position: SlotPosition, analyzer, *,
             construct: 'SlotConstruct | None' = None,
             signature: 'THIRCallableSignature | None' = None,
             placement: SlotPlacement = SlotPlacement.STATEMENT,
             result_const: bool = False,
             implicit_move: bool = False,
             result: 'ResultRepresentation | None' = None,
             form: 'BindingForm | None' = None) -> 'Slot | None':
    """THE slot builder: the complete contract of the place a value of
    declared type `t` lands in at `position` -- what it holds, how the
    position represents it, how it is constructed, what it obliges its
    source to outlive, where a temporary may go, the class of its storage
    type and, for a tuple, the slot of each element. A RETURN slot's type
    and representation are its body's `signature`'s (None for a body with
    no result), or -- for a result position the signature does not
    describe, a generator's yield -- `t` held as its classified `result`;
    a STORE slot holds `t`'s own storage; a LOCAL slot holds it in its
    binding's `form` (`result_const`: the binding is const). None for no
    type."""
    if position is SlotPosition.RETURN and result is not None:
        if t is None:
            return None
        rep, stored, trait, form = _result_layout(result, t)
        return _built_slot(
            t, storage_type(t), rep, position, SlotConstruct.RETURN,
            analyzer, placement=placement,
            const=result_const or is_readonly_result_type(t),
            stored=stored, implicit_move=implicit_move, trait=trait,
            form=form)
    if position is SlotPosition.RETURN:
        assert signature is not None, (
            "a body with a result lowers under its signature")
        rt = signature.return_type
        if isinstance(unwrap_readonly(unwrap_ref_type(rt)), VoidType):
            return None
        return _built_slot(
            rt, storage_type(rt), signature.return_representation,
            position, SlotConstruct.RETURN, analyzer, placement=placement,
            const=result_const or is_readonly_result_type(rt),
            getter=signature.storage_reference_result,
            implicit_move=implicit_move)
    if t is None:
        return None
    if position is SlotPosition.LOCAL:
        # A local holds its value in its binding's form: by value, by
        # reference, by pointer, or a tuple in its storage or borrow form.
        assert form is not None and construct is not None, (
            "a local slot names its binding form and its construction")
        rep = (return_representation(t) if form in _BORROW_TUPLE_FORMS
               # A generic `T | None` local holds the instantiation's form.
               else Representation.TRAIT
               if (form is BindingForm.VALUE
                   and trait_form_local(t) is not None)
               else _LOCAL_REPRESENTATION[form])
        return _built_slot(t, storage_type(t), rep, position, construct,
                           analyzer, placement=placement,
                           const=result_const or is_readonly_result_type(t),
                           form=form)
    if position is SlotPosition.PARAM:
        # Bound for the call's duration; a tuple holds each element as the
        # signature passes it (`TupleType._param_spelling`), an
        # `Own[tuple[...]]` every element's storage.
        return _built_slot(t, storage_type(t), return_representation(t),
                           position, SlotConstruct.PASS, analyzer,
                           placement=placement,
                           const=result_const or is_readonly_result_type(t))
    assert construct is not None, "a stored slot names its construction"
    return _built_slot(t, storage_type(t), Representation.STORAGE, position,
                       construct, analyzer, placement=placement)


_PASSING_REPRESENTATION = {
    ParamPassing.VALUE: Representation.STORAGE,
    ParamPassing.OWN: Representation.STORAGE,
    ParamPassing.VIEW: Representation.VIEW,
    ParamPassing.CONST_REF: Representation.REFERENCE,
    ParamPassing.MUT_REF: Representation.REFERENCE,
    ParamPassing.TRAIT: Representation.TRAIT,
}


class ParamSlotClass(Enum):
    """How a parameter binds the caller's argument, from the passing its
    contract publishes: its own value (a scalar, a by-value record, an
    owned value type, a `Ptr` passed by value), a `str` / `bytes` view, an
    open `T` through its trait, a reference to the caller's object (`T&`,
    `const T&`, `T&&`), or a borrow pointer at it (an Optional's or a
    union's borrow form).

    Not the slot's `Representation` (`_PASSING_REPRESENTATION`), which
    says how the conversion holds the value it builds: an `Own[T]`
    parameter binds the caller's object by reference (`T&&`, the class
    REFERENCE) while its value is the parameter's own storage (STORAGE), and
    a borrow pointer points at the caller's object (POINTER) whose value
    the slot reads as a reference (REFERENCE)."""
    VALUE = auto()
    VIEW = auto()
    TRAIT = auto()
    REFERENCE = auto()
    POINTER = auto()


_PASSING_CLASS = {
    ParamPassing.VALUE: ParamSlotClass.VALUE,
    ParamPassing.VIEW: ParamSlotClass.VIEW,
    ParamPassing.TRAIT: ParamSlotClass.TRAIT,
    ParamPassing.CONST_REF: ParamSlotClass.REFERENCE,
    ParamPassing.MUT_REF: ParamSlotClass.REFERENCE,
    ParamPassing.OWN: ParamSlotClass.REFERENCE,
}


def param_slot_class(t: TpyType, contract: 'ParamContract'
                     ) -> ParamSlotClass:
    """The class of the parameter of declared type `t` its contract
    describes."""
    passing = contract.passing or t.param_passing(contract.const)
    if passing is ParamPassing.POINTER:
        return (ParamSlotClass.VALUE
                if contract.pointer is PointerKind.BY_VALUE
                else ParamSlotClass.POINTER)
    return _PASSING_CLASS[passing]


def param_slot(t: TpyType, contract: 'ParamContract', analyzer, *,
               placement: SlotPlacement = SlotPlacement.STATEMENT,
               instantiated: 'TpyType | None' = None,
               retained: bool = False,
               trait_arg: 'TraitArg | None' = None) -> Slot:
    """The slot of a call's parameter of declared type `t`, held as the
    callee's published contract passes it -- a `str` view as the view, an
    open `T` through its trait, a reference const where the callee's
    verdict says so -- and bound for the call (`FULL_EXPRESSION`). A
    generic callee's parameter holds the type its call `instantiated` it
    at; `retained`: the argument's compound statement keeps it
    (`Slot.retained`). `trait_arg`: the callee's generic `T | None` declaration
    and the template argument this call emits for its `T`, where that makes
    the parameter differ from the twin's (`Slot.trait_arg`); the slot is
    then the callee's trait (`TraitAbi.OPT_VAL_OR_PTR`)."""
    passing = contract.passing or t.param_passing(contract.const)
    if passing is ParamPassing.POINTER:
        rep = (Representation.STORAGE
               if contract.pointer is PointerKind.BY_VALUE
               else Representation.REFERENCE)
        const = contract.const_pointee
    else:
        rep = _PASSING_REPRESENTATION[passing]
        # A reference is the const one the signature spells; the const
        # verdict alone does not make a `T&` bind an rvalue.
        const = (passing is ParamPassing.CONST_REF
                 if rep is Representation.REFERENCE else contract.const)
    st = storage_type(instantiated or t)
    # A still-open `T | None` parameter is `opt_val_or_ptr_t<T>`: a value
    # Optional or a pointer, as the instantiation decides.
    open_opt = (passing is ParamPassing.TRAIT and isinstance(st, OptionalType)
                and st.uses_generic_param_trait())
    slot = _built_slot(t, st, rep,
                       SlotPosition.PARAM, SlotConstruct.PASS, analyzer,
                       placement=placement, const=const,
                       trait=(TraitAbi.OPT_VAL_OR_PTR
                              if open_opt or trait_arg is not None else None))
    if trait_arg is not None:
        slot = replace(slot, trait_arg=trait_arg)
    return replace(slot, lifetime=SlotLifetime.FULL_EXPRESSION,
                   materializer=contract.materializes, retained=retained,
                   rvalue_only=contract.frame_captured)


def deduced_slot(contract: 'ParamContract', twin: TpyType,
                 twin_contract: 'ParamContract', analyzer, *,
                 placement: SlotPlacement = SlotPlacement.STATEMENT,
                 retained: bool = False) -> Slot:
    """The slot a deduced protocol parameter under `contract`
    (`Materializer.DEDUCED`) takes its argument at, as its concrete twin --
    a parameter of type `twin` under `twin_contract` -- takes it: at a
    generator or coroutine factory what the twin's frame holds
    (`frame_member_slot`); at a call the twin's parameter slot (a value, a view, a reference, or the borrow
    pointer of an Optional / a union of records)."""
    if contract.frame_captured:
        return frame_member_slot(twin, twin_contract, analyzer,
                                 placement=placement)
    return replace(param_slot(twin, twin_contract, analyzer,
                              placement=placement, retained=retained),
                   materializer=Materializer.DEDUCED)


def frame_member_slot(twin: TpyType, contract: 'ParamContract', analyzer, *,
                      placement: SlotPlacement = SlotPlacement.STATEMENT
                      ) -> Slot:
    """The slot a generator / coroutine frame's deduced protocol member
    takes its argument at: what the frame of its concrete twin -- a
    parameter of type `twin`, under `contract` -- holds there
    (`classify_param_kind`). A reference parameter is bound in place; a
    borrow pointer (a pointer-repr Optional, a pointer variant, a borrow
    tuple) is the twin's parameter, the member direct-initialized from it;
    any other kind is the member's own storage, direct-initialized as the
    twin's frame constructor initializes it (a scalar or a range copied,
    an owned `str` from its view, a `BigInt` or value tuple from its const
    reference)."""
    kind = classify_param_kind(twin, lambda _t: False)
    if kind is FrameCaptureKind.REF:
        slot = param_slot(twin, contract, analyzer, placement=placement)
    elif kind is FrameCaptureKind.POINTER:
        slot = replace(param_slot(twin, contract, analyzer,
                                  placement=placement),
                       construct=SlotConstruct.DIRECT_INIT)
    else:
        slot = slot_for(twin, SlotPosition.STORE, analyzer,
                        construct=SlotConstruct.DIRECT_INIT,
                        placement=placement)
    return replace(slot, lifetime=SlotLifetime.FULL_EXPRESSION,
                   materializer=Materializer.DEDUCED)


def _result_layout(result: 'ResultRepresentation', t: TpyType
                   ) -> 'tuple[Representation, bool, TraitAbi | None, BindingForm | None]':
    """How a classified result position holds `t`: its representation,
    whether a tuple holds every element as storage (rather than each as
    its own result would be), the template an open `T` is spelled
    through, and the form a borrow is held in where it is not the
    reference the representation gives (an async payload's pointer)."""
    if result is ResultRepresentation.RESULT_TUPLE:
        return return_representation(t), False, None, None
    if result is ResultRepresentation.YIELD_BORROW:
        return Representation.REFERENCE, False, None, None
    if result is ResultRepresentation.YIELD_TRAIT:
        return Representation.TRAIT, False, TraitAbi.YIELD_SLOT, None
    if result is ResultRepresentation.ASYNC_POINTER:
        # A Poll payload travels by value up the poll chain, which no C++
        # reference does: the borrow is its pointer.
        return Representation.REFERENCE, False, None, BindingForm.POINTER
    if result is ResultRepresentation.ASYNC_TRAIT:
        return (Representation.TRAIT, False,
                (TraitAbi.OPT_VAL_OR_PTR if generic_opt_trait_type(t) is not None
                 else TraitAbi.VAL_OR_PTR), None)
    assert result is ResultRepresentation.STORAGE, result
    # A declared view is held by value but points into storage elsewhere.
    view = return_representation(t) is Representation.VIEW
    return ((Representation.VIEW if view else Representation.STORAGE), True,
            None, None)


def result_cpp(signature: 'THIRCallableSignature',
               render: 'Callable[[TpyType], str]') -> str:
    """The C++ result type a signature spells, in the form it returns its
    result (`ReturnPassing`): a by-value or template-dependent result as
    its storage type, spelled by the module's renderer; a reference, a
    pointer, a tuple of element forms or a view as the type returns it,
    const for a readonly result."""
    rt = signature.return_type
    if generic_opt_trait_type(rt) is not None:
        # An open `T | None` result is the def twin's trait form.
        return (rt.to_cpp_return_const() if is_readonly_result_type(rt)
                else rt.to_cpp_return())
    if rt.return_passing() in (ReturnPassing.VALUE, ReturnPassing.TRAIT):
        return render(storage_type(rt))
    return (rt.to_cpp_return_const() if is_readonly_result_type(rt)
            else rt.to_cpp_return())


def field_slot_use(slot: 'TpyType | None', construct: SlotConstruct,
                   analyzer, placement: SlotPlacement) -> _ExprUse:
    """The use a STORE slot (a record field, an element, an owning
    argument) hands its source, decided once per statement from the
    declared slot -- a field write assigns, a member-init
    direct-initializes. It grants its source the temporary path wherever it
    sits (grant vs placement: `SlotPlacement`). Each site then names its
    sink and verdict with `dataclasses.replace`, keeping the slot."""
    return _ExprUse(
        dest=slot_for(slot, SlotPosition.STORE, analyzer,
                      construct=construct, placement=placement),
        lifetime=slot_lifetime(slot), allow_temps=True)


def yield_slot(lc: '_LowerCtx') -> 'Slot | None':
    """The slot a generator's `yield` hands its value to: the yielded
    element held as `yield_result_representation` says. A frame member
    is no id-expression of the `__next__` body, so nothing moves implicitly:
    a move out of the frame is spelled."""
    yt = lc.func.generator_yield_type
    if not isinstance(yt, TpyType):
        return None
    rep = yield_result_representation(yt)
    slot = slot_for(yt, SlotPosition.RETURN, lc.analyzer, result=rep,
                    implicit_move=False)
    if slot is None:
        return None
    # A storage element slot is `std::optional<storage_t<T>>` at every `T`.
    return replace(slot, decl_cpp=frame_result_cpp(
        result_decl(lc.func, member=False).type, lc.render_type, generator=True),
                   none_in_place=rep is ResultRepresentation.STORAGE)


def async_payload_slot(lc: '_LowerCtx') -> 'Slot | None':
    """The slot an async body's `return` hands its value to: the declared
    result held as its ASYNC_PAYLOAD classification says (a borrow as its
    pointer, an open `T` through `val_or_ptr_t<T>`). The printer binds the
    payload to a local before `Poll::ready`, so nothing moves implicitly: a
    move out of the frame is spelled."""
    rt = lc.func.return_type
    if not isinstance(rt, TpyType) or isinstance(
            unwrap_readonly(unwrap_ref_type(rt)), VoidType):
        return None
    slot = slot_for(rt, SlotPosition.RETURN, lc.analyzer,
                    result=classify_result_representation(
                        rt, position=ResultPosition.ASYNC_PAYLOAD),
                    implicit_move=False)
    return (replace(slot, decl_cpp=frame_result_cpp(
        result_decl(lc.func, member=False).type, lc.render_type, generator=False))
            if slot is not None else None)


def narrow_alias_taken(bound_names, frame_field_names, *,
                       frame_self: bool, module_globals) -> 'frozenset[str]':
    """The body-wide half of the names a synthesized narrowing alias must not
    take: every binding the body makes (params, locals declared anywhere --
    including inside the very branch the alias opens -- `for`/`with` targets,
    walrus targets, comprehension, `except as`, `match` capture and lambda
    params, nested-def names), a resumable frame's fields, and the module's
    own globals (a body that only READS one never binds it, so no body scan
    can see it).

    Body-wide rather than in-scope: an alias declared at branch entry stays
    live to the closing brace, so a same-spelled binding LATER in that scope
    is a redeclaration and one in an inner scope (a comprehension's loop var)
    shadows the alias for the reads inside it.

    Shared with `lower_resumable`'s admission scan, which runs before a
    `_LowerCtx` exists."""
    taken = frozenset(bound_names) | frozenset(frame_field_names)
    if frame_self:
        # A resumable frame stores its receiver as the reference `__self`,
        # which is not one of its FIELDS -- so nothing above sees it, and a
        # fieldless frame would report nothing at all. A plain method's
        # receiver is `this`, which is no name an alias can take.
        taken = taken | {"__self"}
    return taken | frozenset(module_globals)


# --- F1 form slice: single-assignment non-value record locals + field reads ---

class _ParamFacts(NamedTuple):
    """The param-keyed name sets of `_Prescan`, derived from a signature's
    `(name, type)` pairs. Field names match the `_Prescan` attributes."""
    # Param names, for checks that must tell a param from a local (a str
    # param's aug-assign would need the owned-copy prologue -- see
    # _str_aug_append_ok).
    param_names: set[str]
    # Own[str]/Own[bytes] params: the signature spells the OWNED type by
    # value, so their name reads are STORAGE -- carved out of the
    # param-implies-view verdicts (`_str_name_form`/`_bytes_name_form`).
    owned_viewfam_params: set[str]
    # `Own[tuple[...]]` params: the signature binds the STORAGE tuple by
    # value, so an element read is a `T&`/value -- never the borrow
    # param's deref-flagged `(*std::get<i>(p))` (the alias-decl
    # predicate keys on this; the expr type strips Own and cannot tell).
    own_tuple_params: set[str]
    # Value-repr Optional[cheap scalar] params (`int32 | None`): a
    # `return <param>` into a value-optional return slot passes the WHOLE
    # optional bare (deref-on-narrow stripped), so return lowering keys on
    # this to admit a narrowed param name the generic tail would deref.
    value_opt_params: set[str]


def _param_facts(params, analyzer) -> _ParamFacts:
    return _ParamFacts(
        param_names={n for n, _t in params},
        owned_viewfam_params={
            n for n, t in params if _own_viewfam_param(t) is not None},
        own_tuple_params={
            n for n, t in params
            if isinstance((_otp := unwrap_readonly(unwrap_send_sync(t))),
                          OwnType)
            and isinstance(unwrap_readonly(_otp.wrapped), TupleType)},
        value_opt_params={
            n for n, t in params
            if _value_opt_scalar(t, analyzer) is not None},
    )


def body_placement(func: TpyFunction, analyzer) -> 'PlacementTable':
    """Where sema placed `func`'s locals: every analyzed body has a table,
    so a miss is an internal error, never an empty answer."""
    return analyzer.function_placements[func]


class _Prescan:
    """Per-function prescan facts the binding classifier reads -- the same sets
    codegen seeds into ctx (see setup_body_scope), recomputed here from the
    analyzer so lowering classifies identically without a CodeGenContext."""
    __slots__ = ("reassigned", "rvalue_reassigned", "nonlocal_names",
                 "hoisted", "escape_hoisted", "move_through",
                 "alias_sources", "owned_viewfam_params",
                 "value_opt_params", "param_names", "bound_names",
                 "module_global_names",
                 "own_tuple_params",
                 "has_self", "is_constructor", "global_seeded", "global_readonly",
                 "global_cpp", "global_write_cpp", "native_globals",
                 "global_slots", "placement")

    def __init__(self, func: TpyFunction, analyzer,
                 placement: 'PlacementTable | None' = None) -> None:
        self.placement: PlacementTable = (
            placement if placement is not None
            else body_placement(func, analyzer))
        (self.param_names, self.owned_viewfam_params, self.own_tuple_params,
         self.value_opt_params) = _param_facts(func.params, analyzer)
        # Whether the callable has a `self` receiver (instance method) -- the
        # lowering arms that treat the name `self` specially (the return-self arm,
        # the self-rebind rejects) key on this so a free function's local or
        # param that merely SHARES the name is not misclassified.
        self.has_self = bool(func.is_method and not func.is_staticmethod)
        # A constructor body: field writes here interact with the ctor MIL /
        # non-default-constructible-field emit (a separate deletion target),
        # so the plain-record field-write rung stays a method/function-body
        # shape and rejects in this position.
        self.is_constructor = bool(func.is_method and func.name == "__init__")
        # `global`-declared names lower_function seeded into scope (eligible
        # same-module scalar globals); the TpyGlobal lowering arm keys on it.
        self.global_seeded: frozenset[str] = frozenset()
        # Same-module value globals seeded READ-ONLY (never assigned in this
        # body -- see _seed_readonly_globals); the name-read witness keys on it.
        self.global_readonly: frozenset[str] = frozenset()
        # Read-only-seeded native/imported value globals: name -> the
        # PRE-RENDERED spelling THIRName.cpp carries (qualify_native_name /
        # imported_variable_cpp). Disjoint from global_readonly (those
        # render bare).
        self.global_cpp: dict[str, str] = {}
        # WRITE-seeded native-linkage globals: name -> the BARE C-name
        # target spelling the global-write arm uses
        # (`native_global_names.get(name, name)`, unqualified).
        self.global_write_cpp: dict[str, str] = {}
        # POINTER-SLOT globals seeded read-only (non-value record/container
        # `T* g{};` slots): also a pointer record, so reads take the slot
        # renders (`(*g)`, `g->`, `&(*g)`); imported ones carry their
        # qualified spelling in global_cpp.
        self.global_slots: frozenset[str] = frozenset()
        # Module native-linkage globals (name -> C/C++ symbol,
        # module_native_global_names; lower_function threads them through);
        # the try hoist arm rejects a colliding predecl name, and the
        # spelled-read witness keys native vs imported on membership.
        self.native_globals: 'Mapping[str, str] | frozenset[str]' = frozenset()
        scan = analyzer.function_scan_results.get(func)
        global_decls = analyzer.function_global_decls.get(func, set())
        # Every name the body binds anywhere, params included -- the set a
        # SYNTHESIZED local (a narrowing extraction alias) must stay clear of.
        # Body-wide on purpose: `declared` at the site only holds the bindings
        # made BEFORE it, and a later same-spelled declaration collides just
        # as hard.
        self.bound_names: frozenset[str] = frozenset(
            self.param_names | (scan.bound_names() if scan else set()))
        # Module-scope names (globals, functions, records, imports): a body
        # that only READS one binds nothing, so `bound_names` cannot see it,
        # yet a synthesized local spelled the same hides it for the rest of
        # the scope.
        self.module_global_names: frozenset[str] = frozenset(
            analyzer.global_ns.all_bindings())
        self.reassigned = (scan.reassigned - global_decls) if scan else set()
        # F2d: the subset reassigned with an rvalue source (the rebind-slot
        # trigger -- mirrors codegen's `ctx.rvalue_reassigned_vars` seeding).
        self.rvalue_reassigned = (
            (scan.rvalue_reassigned - global_decls) if scan else set())
        # Names a NESTED def rebinds through `nonlocal` -- set by the
        # nested-def lowering scope; the enclosing function's storage, so
        # no reseat inside the lambda may take a slot of its own.
        self.nonlocal_names: set[str] = set()
        self.hoisted = analyzer.function_hoisted_vars.get(func, set())
        # The scope-escape subset of `hoisted` (a `try`'s predeclarations
        # are no escape): the storage policy's `hoisted` input.
        self.escape_hoisted = self.placement.entry_backed_names()
        self.move_through = analyzer.function_move_through_vars.get(
            func, set())
        # The `del x` move-sink skip: names some alias binds to (codegen's
        # `ctx.aliased_vars` -- moving from them would gut the alias).
        self.alias_sources = set(scan.alias_sources.values()) if scan else set()

    def binds_global(self, name: str) -> bool:
        """Does `name` read as a module GLOBAL in this body? The seeding
        decides it and already excludes a sema-hoisted name -- Python
        scoping makes a name the function assigns a LOCAL, whatever the
        module binds. Asking the seeding is not the same as asking the
        module's native-global map: the NAME of a native global says
        nothing about this body's scope, and shadowing one is ordinary
        Python."""
        return (name in self.global_seeded
                or name in self.global_readonly
                or name in self.global_cpp
                or name in self.global_slots)

    def namespace_scope_names(self) -> frozenset[str]:
        """Every name the body reads at C++ NAMESPACE scope. A closure
        names these directly instead of capturing them -- capturing a
        namespace-scope object is ill-formed C++. Wider than
        `binds_global`, which answers about this body's scope: a
        write-seeded and a native-linkage global are namespace-scope
        objects too."""
        return (frozenset(self.global_readonly)
                | frozenset(self.global_slots)
                | frozenset(self.global_cpp)
                | frozenset(self.global_write_cpp)
                | frozenset(self.global_seeded)
                | frozenset(self.native_globals))


def prescan_without(prescan: _Prescan, names: AbstractSet[str]) -> _Prescan:
    """A copy of `prescan` with `names` stripped from the per-name facts an
    inner scope binding them does not inherit -- the view `shadow_scope`
    gives the lowering of that scope, for the planner."""
    out = copy.copy(prescan)
    for a in _SHADOWED_PRESCAN_FACTS:
        setattr(out, a, _without_names(getattr(prescan, a), names,
                                       shared=True))
    return out


def nested_def_own_scan(func: TpyFunction, analyzer):
    """A nested def's own reassignment scan, without the enclosing body's:
    sema's stored one, else a scan of its body with its params declared."""
    own_scan = analyzer.function_scan_results.get(func)
    if own_scan is None:
        own_scan = scan_reassigned_vars(
            func.body, pre_declared={p for p, _ in func.params})
    return own_scan


def nested_def_prescan(func: TpyFunction, outer: _Prescan, analyzer,
                       nonlocal_names: 'AbstractSet[str]') -> _Prescan:
    """The prescan a nested def's body lowers (and plans) under: its own
    scan joined with the enclosing function's. Nested defs have no stored
    move-through facts, so outer names cannot lend them."""
    prescan = _Prescan(func, analyzer)
    # Module-level facts carry over; the nested func has no global decls
    # (gate-rejected), so the seeded-globals gating fields stay empty.
    prescan.native_globals = outer.native_globals
    prescan.global_readonly = outer.global_readonly
    prescan.global_cpp = outer.global_cpp
    # A CAPTURED outer param keeps its outer render inside the lambda (the
    # capture holds the enclosing signature's form -- a `str` param is a
    # `std::string_view` on both sides), so the form predicates that ask
    # "is this name a param" must see the outer names too.
    prescan.param_names = prescan.param_names | outer.param_names
    prescan.owned_viewfam_params = (prescan.owned_viewfam_params
                                    | outer.owned_viewfam_params)
    # The nested body's OWN rebinds join the outer sets: a local the nested
    # def declares and rebinds is a rebind-slot pointer-local like any
    # other (its rebinds carry sema's storage verdict), while a captured
    # name keeps the outer classification.
    own_scan = nested_def_own_scan(func, analyzer)
    prescan.reassigned = outer.reassigned | own_scan.reassigned
    prescan.rvalue_reassigned = (outer.rvalue_reassigned
                                 | own_scan.rvalue_reassigned)
    prescan.nonlocal_names = set(nonlocal_names)
    # The nested body's OWN escape hoists join the outer set for the same
    # reason its rebinds do: a local it declares and lends past a loop needs
    # its slot inside the closure body.
    prescan.hoisted = outer.hoisted | analyzer.function_hoisted_vars.get(
        func, set())
    prescan.escape_hoisted = (outer.escape_hoisted
                              | prescan.placement.entry_backed_names())
    return prescan


class StorageSlots:
    """The rebind slots of a lowering: each claimed by the write that fills
    it, keyed by its site, and anchored at the function-body-level
    statement containing that write in the final lowered body
    (`THIRStmt.anchored_slots`), which the emitter declares it immediately
    before. A slot every write of a binding refills (a borrow tuple's
    owning-call slot) is anchored at the earliest of those statements. A
    nested def's body is a body of its own."""
    __slots__ = ("_by_site", "_shared", "_order")

    def __init__(self) -> None:
        self._by_site: IdentityMap[object, dict[tuple[int, object],
                                                THIRRebindSlot]] = IdentityMap()
        self._shared: dict[object, THIRRebindSlot] = {}
        self._order: dict[THIRRebindSlot, tuple[int, int, int]] = {}

    def anchor(self, body: 'Iterable[THIRStmt]') -> None:
        """Stamp each statement of a lowered body with the slots its final
        THIR fills, in source order of their sites. Read off the final
        body, so a slot only an abandoned (retried) arm claimed anchors
        nowhere."""
        seen: set[THIRRebindSlot] = set()
        for node in body:
            slots = [s for s in _filled_slots(node) if s not in seen]
            if slots:
                seen.update(slots)
                slots.sort(key=lambda s: self._order[s])
                object.__setattr__(node, "anchored_slots", tuple(slots))

    def stamp(self, node: object, site: object) -> None:
        """Claim the slot of each write among the nodes the lowering of
        `site` (a statement, a walrus) built: a write that fills a slot of
        its own (`own_slot_cpp`) claims the site's, one that refills its
        binding's one slot (`binding_slot_cpp`) claims that."""
        if isinstance(node, THIRStmtSeq):
            for sub in node.stmts:
                self.stamp(sub, site)
            return
        if not isinstance(node, (THIRStmt, THIRWalrus)):
            return
        for rec, elem, write in _rebind_writes(node):
            cpp = write.own_slot_cpp
            if cpp is not None and rec is not None:
                object.__setattr__(write, "own_slot", self.claim(
                    slot_key(rec), site, elem, rec.name, cpp))
        shared = node.binding_slot_cpp
        if shared is not None and node.binding is not None:
            object.__setattr__(node, "own_slot", self.claim_shared(
                slot_key(node.binding), node.binding.name, shared))

    def claim(self, key: object, site: object, elem: int | None,
              name: str, cpp: str) -> THIRRebindSlot:
        """The slot the rebind at `site` (`elem`: its tuple element) fills.
        A site lowered twice (a retried arm) reclaims the same slot."""
        elem_n = -1 if elem is None else elem
        per_site = self._by_site.setdefault(site, {})
        hit = per_site.get((elem_n, key))
        if hit is not None and hit.cpp == cpp:
            return hit
        loc = getattr(site, "loc", None)
        slot = self._new(name, cpp,
                         (loc.line, loc.column, elem_n) if loc is not None
                         else (0, 0, elem_n))
        per_site[(elem_n, key)] = slot
        return slot

    def claim_shared(self, key: object, name: str,
                     cpp: str) -> THIRRebindSlot:
        """The one slot every write of the binding `key` refills."""
        slot = self._shared.get(key)
        if slot is None:
            slot = self._shared[key] = self._new(name, cpp, (0, 0, -1))
            return slot
        assert slot.cpp == cpp, (
            f"the writes of {name!r} disagree on its slot: {slot.cpp} vs {cpp}")
        return slot

    def _new(self, name: str, cpp: str,
             order: tuple[int, int, int]) -> THIRRebindSlot:
        slot = THIRRebindSlot(name=name, cpp=cpp)
        self._order[slot] = order
        return slot


def _iter_thir(roots):
    """Every THIR node under `roots`, the roots included."""
    stack = list(roots)
    while stack:
        node = stack.pop()
        yield node
        stack.extend(iter_children(node))


def _filled_slots(stmt: THIRStmt) -> list[THIRRebindSlot]:
    """The slots the writes under body-level statement `stmt` fill, each
    once; a nested def or a lambda is a body of its own."""
    out: dict[THIRRebindSlot, None] = {}
    stack: list[THIRNode] = [stmt]
    while stack:
        node = stack.pop()
        if isinstance(node, (THIRNestedDef, THIRLambda)):
            continue
        for write in (node, *(w for _, _, w in _rebind_writes(node))):
            slot = getattr(write, "own_slot", None)
            if slot is not None:
                out[slot] = None
        # Pre-order, so sites without a loc keep the order they emit in.
        stack.extend(reversed(list(iter_children(node))))
    return list(out)


def _rebind_writes(node: object) -> Iterator[tuple[
        BindingRepr | None, int | None,
        THIRAssign | THIRPtrLocalRebind | THIRErrorReturnBind
        | THIRTupleElemTarget | THIRWalrus]]:
    """Each `(record, element, write)` of `node` that may fill a slot of
    its own: the write's `own_slot_cpp` says whether it does."""
    if isinstance(node, (THIRAssign, THIRPtrLocalRebind,
                         THIRErrorReturnBind, THIRWalrus)):
        yield node.binding, None, node
    elif isinstance(node, THIRTupleUnpack) and node.tuple_target is not None:
        for t in node.elem_targets:
            yield node.tuple_binding, t.index, t
    elif isinstance(node, THIRTupleUnpack):
        # A per-target unpack's own writes: an owned element handed to a
        # reference local declared ahead fills that local's storage, one
        # slot per target even when two targets name one local.
        for i, w in enumerate(node.writes):
            if isinstance(w, THIRAssign):
                yield w.binding, i, w


@dataclass
class _NarrowScope:
    """Lowering's branch/loop-scoped isinstance-narrowing state.

    `narrowed` maps each U3 isinstance-narrowed source var to its live
    extraction alias
    (`ctx.narrowed_vars`); reads rename, the isinstance condition keeps the
    original variant. `persistent_aliases` holds the names already declared at
    the enclosing C++ scope, for the post-if statement-level extraction's
    collision bump (`__v` -> `__v_2`). `subject_union` records
    each narrowed subject's ORIGINAL union after `declared` is retyped to
    the member. Consumers use it for alias lifting and re-extraction;
    subscript dispatch still follows the narrowed member type.
    `persistent_narrowed` is the
    var-level subset whose live alias is statement-level.
    A branch/loop body lowers under a `snapshot()`, restored at the closing
    brace -- scope-snapshot semantics. NB `_LowerCtx.inline_narrowed`
    stays outside the bundle: it is condition-scoped (its own snapshot in
    `_lower_narrow_cond`), never live across statements."""
    narrowed: dict[str, str] = field(default_factory=dict)
    persistent_aliases: set[str] = field(default_factory=set)
    subject_union: dict[str, UnionType] = field(default_factory=dict)
    union_layouts: dict[str, THIRUnionLayout] = field(default_factory=dict)
    persistent_narrowed: set[str] = field(default_factory=set)
    # Vars narrowed from an ANY subject (D15): consumers keyed on the
    # declared-type classification (print args) read this to pick
    # the Any fall-through render instead of the union reject.
    any_narrowed: set[str] = field(default_factory=set)
    # Vars narrowed via the polymorphic if-init cast: var -> the pre-spelled
    # C++ read (`(*__p_ptr)`), rendered verbatim through THIRName.cpp. No
    # alias statement exists -- the if-init pre-binds the cast pointer.
    spelled: dict[str, str] = field(default_factory=dict)
    # Poly post-if/assert-narrowed vars: var -> the ORIGINAL declared type
    # (the narrow retypes `declared` to the member, but every later cast in
    # a re-narrowing chain must anchor to the source decl, which narrowing
    # never retypes: the pointer-vs-`&` cast-arg spelling, the
    # adapter-vs-dynamic_cast pick, and the readonly const verdict all key
    # on it).
    poly_source: dict[str, TpyType] = field(default_factory=dict)
    # Every synthesized narrowing local currently LIVE in the enclosing scope
    # chain -- branch extraction aliases, the poly if-init cast pointers, and
    # (through `persistent_aliases`) the statement-level ones. The freshness
    # ladder consults it via `_LowerCtx.alias_taken`: two subjects whose
    # spellings collide only AFTER a bump (`a` bumped to `__a_narrowed`
    # because the body binds `__a`, and a nested narrowing of `a_narrowed`)
    # would otherwise both declare the same name, and the inner shadow makes
    # reads of the outer subject return the wrong object.
    live_aliases: set[str] = field(default_factory=set)

    def snapshot(self) -> '_NarrowScope':
        # Field-generic so a new container can't be silently shared: every
        # field is a dict/set, shallow-copied per snapshot.
        return _NarrowScope(**{f.name: getattr(self, f.name).copy()
                               for f in fields(self)})

# Every mutable per-name classification set on _LowerCtx, by scoping rule.
# The mirror of codegen's LocalScopeSnap (codegen_cpp/context.py): a branch
# body lowers over a per-branch `declared` COPY, so the lc-set entries its
# decls register must pop with the branch too -- a same-named sibling-branch
# or post-scope decl would otherwise classify against state its scope never
# saw (the missed-restore bug class).
#
# BRANCH-SCOPED: snapshotted and restored by `branch_scope()`. `narrow` joins
# the snapshot via its own `snapshot()`.
_BRANCH_SCOPED_SETS = (
    "forbidden_reads", "forbidden_writes",
    # A `static __global_slot_N` allocated inside a branch is scoped to that
    # branch, so the "this global already has a reusable slot" fact must pop
    # with it: a later write outside the branch (or in a sibling branch)
    # allocates its own, while a second write WITHIN the branch reuses.
    "global_slot_assigned",
)
# DELIBERATELY NOT branch-scoped. Registration that must survive a scope
# (with-targets, match full-binds) is done by ORDERING:
# the caller registers in its own frame, outside the inner push/pop.
#   unhandled_hoists -- function-scoped residue ledger; branch drains ARE the
#       accounting, restoring them would fake un-lowered hoists.
#   nested_returns -- function-scoped resumable accumulator (counted to
#       tell whether a leaf compound returns).
#   inline_narrowed -- condition-scoped: saved/restored by _lower_narrow_cond
#       within a single condition, never live across statements.
#   tparam_bounds -- init-only per-function fact.
#   frame_local_types -- the frame's resolved slot types, seeded once by
#       lower_resumable (the frame ctx's var_types); a frame field's
#       slot is one type for the whole body, position-blind.
_FUNCTION_SCOPED_STATE = (
    "unhandled_hoists", "nested_returns",
    "inline_narrowed", "tparam_bounds",
    "frame_local_types",
    # Forwarded proto-param aliases (`xs = it` in a resumable): a
    # compile-time name->param map seeded once at entry, never mutated.
    "forwarded_map",
    # Module-init facts: seeded once from the module's globals / import list
    # and never branch-scoped -- a global's slot identity and an import's
    # chain do not change inside a branch.
    "import_calls",
    "pre_decl_import_cpp",
    # The memoized body-wide half of `alias_taken`: keyed on the state it
    # reads, so a branch cannot make it stale.
    "_alias_taken_memo",
)

# Every per-name classification an inner Python scope (a nested def, a
# lambda) would otherwise inherit from the enclosing body: `shadow_scope`
# strips the names the inner scope binds from each. The branch-scoped sets,
# plus the frame layout, alias and sema-ownership facts that are
# function-scoped for the ENCLOSING body. The lazily computed borrow-tuple
# const sets and the alias memo stay out: a restore would discard a result
# computed inside the scope while its computed-flag survives.
_SHADOWED_LC_STATE = _BRANCH_SCOPED_SETS + (
    "inline_narrowed",
    "forwarded_map",
    "frame_local_types",
    # A module's import spelling for a name it redefines later: an inner
    # binding of that name is the inner local, never the import.
    "pre_decl_import_cpp",
)
# The `_Prescan` twin: the enclosing signature's param facts, its rebind /
# hoist / alias sets, and every seeded-global table. `bound_names` and
# `module_global_names` stay: they fence SYNTHESIZED names, which must avoid
# the shadowed spellings too.
_SHADOWED_PRESCAN_FACTS = _ParamFacts._fields + (
    "reassigned", "rvalue_reassigned", "hoisted", "escape_hoisted",
    "move_through",
    "alias_sources",
    "global_seeded", "global_readonly", "global_cpp", "global_write_cpp",
    "global_slots", "native_globals",
)
# `_NarrowScope` fields keyed by a narrowed subject's name; the alias-name
# registries (`live_aliases`, `persistent_aliases`) stay, for the same
# reason `bound_names` does.
_SHADOWED_NARROW_FACTS = ("narrowed", "subject_union", "union_layouts",
                          "persistent_narrowed", "any_narrowed", "spelled",
                          "poly_source")

# Every other field of the three owners, so each is classified exactly once
# (tpyc/thir/test_shadow_scope_fields.py holds the partition): a name-keyed
# field left out of the shadowed sets leaks the enclosing body's facts into a
# nested def or lambda that rebinds the name.
#
# Shadowed by `shadow_scope` itself rather than through a table.
_SHADOWED_LC_BY_HAND = ("params", "body_params", "narrow", "self_receiver", "member_self",
                        "stmt_entry")
_LC_NOT_NAME_KEYED = (
    # Whether the expression being lowered is a compound head whose state
    # crosses a suspension, and the count naming its frame holders.
    "head_holder_count", "head_holders",
    "bound_roots", "compound_decls",
    "root_place", "root_slot_count",
    "analyzer", "func", "frame", "prescan", "render_type",
    "render_resolve", "render_concept", "record_name", "self_cpp",
    "self_is_pointer", "error_return_cpp",
    "resumable_leaf_mode", "placement",
    "slot_hoist_ok", "in_container_elem", "in_finally_helper", "in_for_body",
    "top_level_scope", "global_binding_scope", "top_level_line",
    "in_nested_def", "module_init_body",
    # A per-body fact a nested def swaps in: how deep the statement sits in
    # regions that stage their results.
    "staged_results",
    # Keyed by statement id / a list of return nodes.
    "import_calls", "nested_returns",
    # The binding table's shadow check: the table models inner scopes itself.
    "table", "cursor", "shadow_report", "move_region",
    # Keyed by a binding's SlotKey and by a write's site identity.
    "storage_slots",
    # Keyed by parse-node identity.
    "lowered_capture", "prelowered", "filled_defaults",
    # The enclosing body's contract; a nested def swaps in its own.
    "signature",
)
_LC_INHERITED_BY_DESIGN = (
    # A lazily computed body-wide memo: a restore would discard a result
    # computed inside the scope.
    "_alias_taken_memo",
    # Per-function residue ledger: `_nested_def_state_scope` swaps in the
    # nested def's own, and a lambda body hoists nothing.
    "unhandled_hoists",
    # Type-param names, not value names; a generic nested def rejects.
    "tparam_bounds",
    # Node-keyed closure sites plus the outer body's entry locals, read only
    # at a top-level closure (inner ones are ineligible), outside its scope.
    "capture_sites",
    # A function-wide id source: a nested scope draws from the same one, so
    # every `THIRTempRead` id stays unique in the emitted function.
    "temp_read_ids",
)
_PRESCAN_NOT_NAME_KEYED = (
    # Facts about the enclosing FUNCTION, not a name: a nested def swaps in
    # its own prescan, and a lambda parameter spelled `self` is shadowed
    # through `self_receiver` / `member_self` instead.
    "has_self", "is_constructor",
    # Keyed by the function's statements.
    "placement",
)
_PRESCAN_INHERITED_BY_DESIGN = (
    # Fences for SYNTHESIZED names, which must avoid shadowed spellings too.
    "bound_names", "module_global_names",
    # Replaced per nested def by `_nested_def_state_scope`; a lambda cannot
    # declare `nonlocal`.
    "nonlocal_names",
)
_NARROW_NOT_NAME_KEYED: tuple[str, ...] = ()
# Alias-name registries: they fence synthesized names, like `bound_names`.
_NARROW_INHERITED_BY_DESIGN = ("live_aliases", "persistent_aliases")


def _without_names(value: AbstractSet[str] | Mapping[str, object] | None,
                   names: AbstractSet[str], *, shared: bool = False
                   ) -> AbstractSet[str] | Mapping[str, object] | None:
    """`value` minus `names`, as a new object so the restore gets the
    original back. With nothing to strip it is returned as is when the
    scope cannot change it in place: None, a frozenset, or `shared`."""
    if value is None:
        return None
    if (all(n not in value for n in names)
            and (shared or isinstance(value, frozenset))):
        return value
    if isinstance(value, Mapping):
        stripped = {k: v for k, v in value.items() if k not in names}
        rewrap = getattr(value, "rewrap", None)
        return rewrap(stripped) if rewrap is not None else stripped
    return value - names


class BindingTableError(RuntimeError):
    """The binding table's planner and the lowering disagree about a scope
    or a record: an internal error, never a user diagnostic."""

    def __init__(self, msg: str) -> None:
        super().__init__(f"binding table: {msg}")


def _is_record_fact(fact: str) -> bool:
    """A stored `BindingRepr` field or one it derives from them."""
    return (fact in BindingRepr.__dataclass_fields__
            or isinstance(getattr(BindingRepr, fact, None), property))


def names_with(binding: Callable[[str], BindingRepr], fact: str
               ) -> NameFacts:
    """The `NameFacts` of one `BindingRepr` field, over `binding`'s
    records."""
    assert _is_record_fact(fact), fact
    return NameFacts(lambda n: bool(getattr(binding(n), fact)))


@dataclass(frozen=True)
class StmtEntry:
    """How a statement was entered: its `_lower_stmt` scope flags, or the
    resumable frame leaf that lowers it (`stmt` None: a frame block's
    position outside its leaves)."""
    stmt: TpyStmt | None
    in_branch: bool = False
    branch_decls_ok: bool = False
    loop_depth: int = 0
    leaf: 'Callable[[TpyStmt], THIRStmt] | None' = None


class CompoundEntry(NamedTuple):
    """A compound statement being lowered: the names its scope declares,
    the pre-declarations nested statements place in front of it
    (`root_placement`), and the loop depth it sits at."""
    stmt: TpyStmt
    declared: 'dict[str, TpyType]'
    decls: 'list[HoistDecl]'
    loop_depth: int


class _LowerCtx:
    """Per-function lowering state threaded through `_lower_stmt`.

    `render_type` renders a decl C++ type the way codegen does
    (`TypeResolver.type_to_cpp`): it qualifies cross-module records and resolves
    the live module, which `TpyType.to_cpp()` does not, so it -- not `to_cpp()` --
    is the correct source for an F1 borrow local's cpp_type. The default
    (`to_cpp`) is for analyzer-only callers (dump / standalone lowering) that
    never hit a non-value local."""
    __slots__ = ("analyzer", "func", "frame", "prescan", "render_type",
                 "render_resolve", "tparam_bounds",
                 "forwarded_map",
                 "params", "body_params", "in_nested_def", "capture_sites",
                 "self_receiver", "self_cpp", "self_is_pointer",
                 "record_name",
                 "resumable_leaf_mode", "placement", "slot_hoist_ok",
                 "in_container_elem",
                 "nested_returns", "in_finally_helper",
                 "frame_local_types",
                 "unhandled_hoists", "narrow",
                 "inline_narrowed", "forbidden_reads", "forbidden_writes",
                 "error_return_cpp",
                 "render_concept",
                 "top_level_scope", "module_init_body",
                 "global_binding_scope", "global_slot_assigned",
                 "in_for_body",
                 "import_calls", "pre_decl_import_cpp", "top_level_line",
                 "member_self", "_alias_taken_memo",
                 "table", "cursor", "shadow_report", "move_region",
                 "storage_slots", "lowered_capture", "signature",
                 "staged_results", "prelowered", "temp_read_ids",
                 "stmt_entry", "head_holder_count",
                 "head_holders", "bound_roots",
                 "compound_decls", "root_place",
                 "root_slot_count", "filled_defaults")

    def __init__(self, func: TpyFunction, analyzer, render_type,
                 self_receiver: str | None = None,
                 record_name: str | None = None,
                 self_cpp: str = "this",
                 self_is_pointer: bool = True,
                 render_resolve=None,
                 render_concept=None,
                 top_level_scope: bool = False,
                 placement: 'PlacementTable | None' = None) -> None:
        self.analyzer = analyzer
        self.func = func
        # The arguments sema filled from their callees' defaults, which
        # the call-argument entries spell from the root (`_filled_scope`).
        self.filled_defaults: 'IdentitySet' = analyzer.ctx.filled_defaults
        # The published frame whose leaves this lowers (its holders: the
        # pointer slots, the kept-whole loop sources, the promoted with
        # managers); None outside a resumable body.
        self.frame: 'THIRResumableFrame | None' = None
        # The expression being lowered and how long its value lives
        # (`frame_seat.Hand`), or, at a statement, what the statement hands
        # each of its expressions (`stmt_bound`): every operand below takes
        # its bound from these through `bound_rule` (`bound_of`), and its
        # keep from the statement's plan (`planned`).
        self.bound_roots = BoundScope(())
        # Each enclosing compound statement being lowered: the statement,
        # the names its scope declares (`declared`), the pre-declarations a
        # statement nested in it adds in front of it (`root_slot`), and the
        # loop depth it sits at.
        self.compound_decls: 'list[CompoundEntry]' = []
        # Where the root a `with` item's target borrows goes while the item
        # is lowered (`root_placement`).
        self.root_place: 'RootPlacement | None' = None
        self.root_slot_count = 0
        self.head_holder_count = 0
        # Every HEAD_ARG holder the body's leaves were given, in order: the
        # frame declares a field for each one a leaf still names.
        self.head_holders: list[THIRFrameHolder] = []
        self.capture_sites = CaptureSites(func, eligible=not (
            top_level_scope or func.is_async or func.is_generator or func.error_return
            or func.type_params
            or func.is_staticmethod or func.is_classmethod or func.is_consuming
            or func.is_property_getter or func.is_property_setter
            or func.is_auto_own_borrowing_clone or func.is_auto_own_consuming_clone
            or func.auto_readonly_polarity is not None
            or (func.is_method and func.name != "__init__"
                and func.name.startswith("__") and func.name.endswith("__"))))
        self.global_binding_scope = not (func.is_async or func.is_generator)
        # The SIGNATURE params this body is lowered against.
        self.params = tuple(func.params)
        # Those params as the body publishes them (`body_params`), each with
        # its declaration; set before the body's statements lower.
        self.body_params: 'tuple[THIRParam, ...]' = ()
        self.prescan = _Prescan(func, analyzer, placement)
        # Module-init walk: names live at NAMESPACE scope (pre-declared by the
        # generator, so every write is an assignment), slot temps are `static
        # __global_slot_N`, and non-value globals are writable pointer slots --
        # the global variable model, not a function-local one.
        self.top_level_scope = top_level_scope
        # The body is `__tpy_init` or a def nested in it, whose slots the
        # emit spells as module-init `static` slots too: a nested def swaps
        # `top_level_scope` out, never this.
        self.module_init_body = top_level_scope
        # Inside a for-each BODY with an element type -- the sole
        # namespace-push site, which is what drops `static` on in-branch
        # global-slot decls (if/while/with/try bodies keep global_ns).
        self.in_for_body = False
        # Pointer-slot globals whose static slot has already been emitted -- a
        # SECOND rvalue write would have to reuse that slot (the
        # `rebind_slots` lookup), a render this slice does not emit.
        self.global_slot_assigned: set[str] = set()
        # Per-import `__tpy_init()` chain, keyed by statement id and resolved
        # once per compilation (`ModuleInfo.init_calls`, handed to
        # `lower_top_level`): the dedup is order- and state-dependent, so it
        # is decided over the whole list rather than re-derived mid-walk.
        self.import_calls: dict[int, tuple[str, ...]] = {}
        # Imported names this module redefines at top level: name ->
        # (decl_line, qualified import spelling). Reads BEFORE decl_line
        # take the import; `top_level_line` is the module-init walk's
        # position.
        self.pre_decl_import_cpp: dict[str, tuple[int, str]] = {}
        self.top_level_line: int = 0
        self.render_type = render_type or (lambda t: t.to_cpp())
        # `TypeResolver.resolve_type` (Pending view/container resolution) --
        # the nested-def lambda header spells params/returns through it
        # (`resolve_type(t).to_cpp_param(name)`).
        # Identity for analyzer-only callers, whose value-scalar fixtures
        # never carry a Pending type.
        self.render_resolve = render_resolve or (lambda t: t)
        # The codegen renderer of "the template argument of a protocol
        # param is one of these alternatives" (`concept_test_cpp`): a
        # (var_name, alternatives, declared_type, negated) -> cpp callable
        # bound at the driver seam. None for analyzer-only callers -- the
        # constexpr arms reject without it.
        self.render_concept = render_concept
        # The receiver name (`self`) when `func` is an instance method, else
        # None: it lowers to a THIRSelf and, unlike a pointer binding, is not
        # a liftable borrow source (`_is_borrow_ptr_local` must never treat it
        # as one). `self_cpp` is its C++ spelling (`this` for a plain method,
        # `__self` for a resumable method coro) and `self_is_pointer` selects
        # `->` vs `.` field/method access -- a plain method's `this` is a
        # pointer (`->`), a coro's `__self` is a `Record&` reference (`.`).
        self.self_receiver = self_receiver
        self.self_cpp = self_cpp
        self.self_is_pointer = self_is_pointer
        # An enum companion's method: `self` is the companion's by-value
        # MEMBER, read as a plain name and copied into a closure (the
        # companion is a temporary wrapper).
        self.member_self = False
        # The owning record's name when `func` is a method: `_param_is_const_at`
        # resolves a record param's const verdict from the method's FunctionInfo
        # on this record, not the free-function registry.
        self.record_name = record_name
        # Type-param bounds in scope for this body -- the mirror of codegen's
        # `ctx.current_type_param_bounds` (record bounds, then the function's
        # own overriding them). Sema does not stamp bounds on the
        # TypeParamRef instances in expression types, so bounded-receiver
        # dispatch resolves them by name through this dict.
        self.tparam_bounds: dict = {}
        if record_name:
            ri = analyzer.registry.get_record(record_name)
            if ri is not None and ri.type_param_bounds:
                self.tparam_bounds.update(ri.type_param_bounds)
        if getattr(func, "type_param_bounds", None):
            self.tparam_bounds.update(func.type_param_bounds)
        # Lowering a nested def's body (a C++ lambda): its captures and
        # global bindings are the enclosing body's, never declared here.
        self.in_nested_def: bool = False
        # The enclosing finally / `with` regions whose exits stage a result
        # into a temporary before it is returned.
        self.staged_results: int = 0
        # Forwarded proto-param aliases (`xs = it`): the local's decl emits
        # nothing and every read renders the BACKING param's name
        # (codegen's generator_storage_name substitution). Resumable-only.
        self.forwarded_map: dict[str, str] = {}
        # Resumable CFG leaves reuse statement lowering for compound bodies.
        # Their nested frame writes and async-return shapes reject at the
        # statement arm rather than through a predictive leaf-tree scan.
        self.resumable_leaf_mode = False
        # Whether the expressions being lowered sit in a statement a hoisted
        # temporary can precede (`placement_scope`). A member-init, a
        # base-init argument and a lambda's single-expression body have no
        # such statement: a decl hoisted "before the statement" would land
        # in front of the constructor or outside the lambda.
        self.placement = SlotPlacement.STATEMENT
        # The statement being lowered declares pending named slots before
        # its first line (see `_SLOT_HOIST_STMTS`); off everywhere else, so
        # an unclassified position cannot place one after its use.
        self.slot_hoist_ok = False
        # How the statement enclosing the current position was entered; a
        # rebinding walrus's binding statement lowers the same way.
        self.stmt_entry: StmtEntry | None = None
        # True anywhere inside a container-element subtree, sticky through
        # nesting: the Optional ternary carve-out is only CORRECT at the
        # immediate element (a pointer-form arm deeper in renders ill-formed
        # C++), so this flag exists to REJECT those deeper positions.
        self.in_container_elem = False
        # Returns nested in leaf compounds (THIRResumableReturn), counted so
        # a leaf compound can tell whether its body returns.
        self.nested_returns: list = []
        # True while lowering a helper-based finally body: a `return` there
        # needs the helper's Poll-replay / __finally_stop renders, a named
        # rung -- reject instead of routing through the leaf-return hook
        # (generator bare returns route; see the dispatch return arm).
        self.in_finally_helper = False
        # Resolved frame-local types (the frame ctx's `var_types`): the
        # slot's declared C++ shape, which is NOT the first decl's expression
        # type -- a branch-declared container literal can resolve to a sized
        # Array at one decl site while the frame slot is the merged list.
        # Renders that spell the SLOT (the frame_slot brace-init prefix) must
        # read this, not `declared`. Populated only by `lower_resumable`.
        self.frame_local_types: dict = {}
        # The residue ledger must read the SAME facts `prescan.hoisted` does.
        # Left unseeded, this reject backstop silently admits a body it
        # should reject (top-level hoisting is reachable --
        # `module_init_local` temps are locals of `__tpy_init`, not globals).
        self.unhandled_hoists = set(
            analyzer.function_hoisted_vars.get(func, ()))
        self._alias_taken_memo: 'tuple | None' = None
        # U3/U4 isinstance-narrowing scope (see _NarrowScope's docstring),
        # snapshot/restored around branch and loop bodies.
        self.narrow = _NarrowScope()
        # U4 compound conditions: subject -> (member_cpp, is_ptr) for the
        # alias-free THIRNarrowedRead inside the condition. Strictly
        # condition-scoped -- installed and popped by _lower_narrow_cond,
        # never live across statements (deliberately OUTSIDE _NarrowScope).
        self.inline_narrowed: dict[str, tuple[str, bool, THIRUnionExtraction | None]] = {}
        self.forbidden_reads: set[str] = set()
        self.forbidden_writes: set[str] = set()
        # The enclosing function's @error_return error type render
        # (ctx.current_error_return) -- set by lower_function; drives the
        # return pass-through / return-tier raise admissions and rides
        # THIRFunction into the emit state.
        self.error_return_cpp: 'str | None' = None
        # The binding table and the scope node the walk is at
        # (`bindings.plan_and_install`, before the walk).
        self.table = None
        self.cursor = None
        self.shadow_report = None
        # The rebind slots the writes claim, and where each is declared.
        self.storage_slots = StorageSlots()
        # Parse nodes whose lowered nodes `_lower_expr` records (each one
        # it returned for the node, in order), so a caller can find a
        # written operand inside the conversions an enclosing arm put on it;
        # None when nothing is recorded.
        self.lowered_capture: 'IdentityMap[object, list] | None' = None
        # The contract of the body being lowered (`THIRFunction.signature`),
        # set by its entry before the body lowers; a nested def swaps in its
        # own. None for a body with no result (a constructor, a constant).
        self.signature: 'THIRCallableSignature | None' = None
        # Parse nodes a caller lowered already, which `_lower_expr` returns
        # as they are where it meets them (a value the caller evaluates
        # once, read again inside an enclosing arm); None when none is.
        self.prelowered: 'IdentityMap[object, THIRExpr] | None' = None
        # The ids `THIRArgTemp.read_id` draws from.
        self.temp_read_ids = itertools.count()
        # The names a sink may move inside a `moves_only` region; None
        # outside one, where the binding's record decides.
        self.move_region: frozenset[str] | None = None

    @contextmanager
    def branch_scope(self):
        """One scope pop for every branch-scoped lc name-set (plus `narrow`).

        Restore is by whole-set snapshot, so it is symmetric: in-scope adds
        (branch-local decl registrations) AND removals (the for-each shadow)
        both undo at the pop. Registration that must outlive the scope is the
        caller's job -- perform it in the enclosing frame, after (or outside)
        this context."""
        # `.copy()` covers both shapes here: plain name-sets and the
        # name-keyed dicts.
        saved = [getattr(self, name).copy() for name in _BRANCH_SCOPED_SETS]
        saved_narrow = self.narrow.snapshot()
        try:
            yield
        finally:
            for name, entries in zip(_BRANCH_SCOPED_SETS, saved):
                setattr(self, name, entries)
            self.narrow = saved_narrow

    def alias_taken(self) -> 'frozenset[str]':
        """Names a synthesized narrowing alias must not take -- the one
        registry every minting site consults. See `narrow_alias_taken` for
        the body-wide half; on top of it come the aliases already live in an
        enclosing scope (`_NarrowScope.live_aliases` and its statement-level
        subset `persistent_aliases`), which pop with their branch -- a
        resumable BB's re-established extractions register there too, for the
        BB they are live in.

        The body-wide half is memoized against the state it reads (the
        prescan object, which a nested-def scope SWAPS, the frame's field
        set and the receiver spelling) rather than recomputed per mint: it
        unions every module global, and a narrowing-heavy body mints many."""
        key = (self.prescan, self.frame_field_names(),
               self.self_receiver is not None and self.self_cpp != "this")
        memo = self._alias_taken_memo
        if memo is None or memo[0] != key:
            memo = (key, narrow_alias_taken(
                self.prescan.bound_names, key[1],
                frame_self=key[2],
                module_globals=self.prescan.module_global_names))
            self._alias_taken_memo = memo
        generated = (self.table.generated_names
                     if self.table is not None else frozenset())
        return (memo[1] | self.narrow.live_aliases
                | self.narrow.persistent_aliases | generated)

    @contextmanager
    def prelowering(self, node: object, value: 'THIRExpr | None'):
        """`value` stands for parse node `node` wherever `_lower_expr` meets
        it inside the region (`prelowered`); no-op for a None `value`."""
        saved = self.prelowered
        if value is not None:
            self.prelowered = IdentityMap([*(saved.items() if saved is not None
                                             else ()), (node, value)])
        try:
            yield
        finally:
            self.prelowered = saved

    @contextmanager
    def staged_region(self, staged: bool):
        """A region whose exits run a finally / `__exit__` chain (`staged`):
        a `return` inside it stages its result before the chain runs."""
        self.staged_results += staged
        try:
            yield
        finally:
            self.staged_results -= staged

    @property
    def exit_staged(self) -> bool:
        """An exit from here (a `return`, a return-tier raise or
        propagation) runs a finally / `__exit__` chain first: the one
        verdict every such statement carries as `staged`."""
        return self.staged_results > 0

    @contextmanager
    def live_alias(self, name: str):
        """Hold `name` in the live-alias registry for a region the narrowing
        scope does not bracket -- the poly if-init cast pointer, whose C++
        scope is the whole `if`, both arms included."""
        self.narrow.live_aliases.add(name)
        try:
            yield
        finally:
            self.narrow.live_aliases.discard(name)

    @contextmanager
    def lambda_params(self, params: 'list[tuple[str, TpyType]]'):
        """Read a lambda's params as params inside its body: the closure
        spells them like a def's (a `str` param is a `std::string_view`), so
        the param-implies-view verdicts apply, and they shadow any enclosing
        name of the same spelling. The shadowed enclosing params leave
        `params` outright, so a first-match and a last-match (`dict`) lookup
        agree. (`bound_names` already holds lambda params: the body scan
        counts them.)"""
        with self.shadow_scope({n for n, _t in params}):
            prescan = self.prescan
            self.params = tuple(params) + self.params
            for f, inner in zip(_ParamFacts._fields,
                                _param_facts(params, self.analyzer)):
                setattr(prescan, f, getattr(prescan, f) | inner)
            yield

    def movable_now(self, name: str, read: 'TpyExpr | None' = None) -> bool:
        """Whether a sink here may move `name` at its last use -- the one
        question every move site asks: the binding's record, or the region
        policy inside a `moves_only` region. A `read` keeping a leaf
        (sema's `read_keeps`) moves nowhere whole."""
        if read is not None and self.analyzer.ctx.keeps(read):
            return False
        if self.move_region is not None:
            return name in self.move_region
        rec = self.lookup_binding(name)
        return rec is not None and rec.movable

    def check_record_move(self, read: 'TpyName',
                          moved: 'Iterable[tuple]') -> None:
        """An owning sink's record moves the leaves `moved` of name read
        `read`: none of them may be one the read keeps (sema's
        `read_keeps`), and the planner must let the binding move here -- no
        exception row, or one a record may move (`MoveRow.record_moves`).
        A disagreement is a compiler bug (the record and the planner decide
        from different facts), never a silent copy or a move the
        representation forbids."""
        name = read.name
        kept = self.analyzer.ctx.keeps(read)
        # A move of a path takes every leaf under it, a kept path every
        # leaf under it too: the two overlap where one prefixes the other.
        assert not any(k[:len(m)] == m or m[:len(k)] == k
                       for m in moved for k in kept), (
            "record moves a leaf its read keeps", name, kept)
        if self.move_region is not None:
            assert name in self.move_region, (
                "record moves a name outside the moves_only region", name)
            return
        rec = self.lookup_binding(name)
        assert rec is not None, (
            "record moves a name the binding table does not bind", name)
        row = rec.move_exception
        assert row is None or row.record_moves, (
            "record moves a binding the planner does not move", name, row)

    def binding(self, name: str) -> BindingRepr:
        """The record `name` resolves to where the walk is -- the one
        accessor every per-name representation fact is read through -- or
        `UNBOUND` for a name the table does not bind (a function, a class,
        a synthesized alias, the narrowed `Any` global)."""
        rec = self.lookup_binding(name)
        return UNBOUND if rec is None else rec

    def prior_binding(self, name: str) -> BindingRepr:
        """The record `name` resolves to BEFORE the statement being lowered
        declares anything: a declaration arm asking about an earlier
        binding of the name it is about to declare."""
        key, node = self.cursor
        rec = node.lookup_before(name, key)
        return UNBOUND if rec is None else rec

    def names_with(self, fact: str, *, prior: bool = False) -> NameFacts:
        """The names whose record has `fact`, resolved where the walk is
        NOW (or, with `prior`, before the statement's own declarations),
        for a helper that takes a name set -- a later move of the cursor
        does not change the answer."""
        assert _is_record_fact(fact), fact
        key, node = self.cursor
        if fact == "movable" and self.move_region is not None:
            region = self.move_region
            return NameFacts(region.__contains__)

        def look(n: str) -> bool:
            rec = (node.lookup_before(n, key) if prior
                   else node.lookup(n))
            return rec is not None and bool(getattr(rec, fact))
        return NameFacts(look)

    def lookup_binding(self, name: str) -> 'BindingRepr | None':
        """The record `name` resolves to where the walk is: the scope chain
        at the cursor, and nothing else -- a miss is a name the table does
        not bind here."""
        return self.cursor[1].lookup(name)

    def name_cpp(self, name: str) -> 'str | None':
        """The C++ name of the binding `name` resolves to where the walk is,
        where it is not the Python name (`BindingRepr.cpp_name`); a node
        spells it through `THIRName.spell`."""
        rec = self.lookup_binding(name)
        return None if rec is None else rec.cpp_name

    def captures(self, name: str) -> bool:
        """Whether `name` reads an enclosing body's binding where the walk
        is: a nested def's or a lambda's capture."""
        return self.cursor[1].captures(name)

    def declaring(self, name: str) -> BindingRepr:
        """The record the statement being lowered writes for `name`, for
        the arm that declares it: the binding it reassigns where the chain
        has one, else the record its own site declares, which enters the
        chain only after the statement. A site declaring no record, or two
        of that name, is an internal error."""
        key, node = self.cursor
        rec = node.lookup(name)
        if rec is not None:
            return rec
        rec = self.table.declared_by(key, name) if key is not None else None
        if rec is None:
            raise BindingTableError(
                f"no record for {name!r} declared at "
                f"{type(key).__name__} in {self.func.name}")
        return rec

    @property
    def handed_over_params(self) -> frozenset[str]:
        """The params the caller hands over, which a constructor member-init
        may move: the `Own` params (their records' `owned`) and the
        ownership-transfer tuples (`param_takes_ownership` --
        `std::tuple<A, B*>&&`), which an `owned` record leaves out."""
        root = self.table.root.bindings
        return frozenset(
            pname for pname, ptype in self.params
            if (pname in root and root[pname].owned)
            or (isinstance(ptype, TpyType)
                and param_takes_ownership(ptype)))

    def any_frame_slot(self) -> bool:
        """Whether some frame field visible here is a `frame_slot<T>`: a
        body nested in a resumable one (a frame member def) keeps the
        frame's protocol-iterable fence while it can see one."""
        return any(self.binding(n).frame_slot
                   for n in self.frame_field_names())

    def frame_field_names(self) -> frozenset[str]:
        """The resumable frame's members visible here: the frame records at
        the body's root that a name in scope still resolves to (an inner
        scope that rebinds one shadows it). Empty for every sync body."""
        table = getattr(self, "table", None)
        if table is None:
            return frozenset()
        return frozenset(n for n in table.frame_members
                         if self.binding(n).frame_class is not None)

    def frame_local(self, name: str, *classes: FrameLocalClass) -> bool:
        """Whether `name` is a frame member of one of `classes`."""
        return self.binding(name).frame_class in classes

    def frame_storage_name(self, name: str) -> bool:
        """Whether `name` is a frame local whose storage the frame owns or
        outlives, so a borrow of it stays live across a suspension: a
        `frame_slot`, a pointer-form loop variable / alias / rebind-slot
        local, or a narrowed pointer-repr Optional loop variable (its `T*`
        points into the iterated container)."""
        rec = self.binding(name)
        return (rec.frame_slot
                or rec.frame_class in (FrameLocalClass.LOOP_PTR,
                                       FrameLocalClass.ALIAS_PTR,
                                       FrameLocalClass.REBIND_PTR)
                or rec.opt_ptr_loop_var)

    def plain_frame_field(self, name: str) -> bool:
        """A frame member whose decl / reassign renders as the plain
        position-blind `name = expr;` member assign."""
        return self.binding(name).frame_class in _PLAIN_FRAME_CLASSES

    def frame_own_tuple_type(self, name: str) -> 'TpyType | None':
        """A frame member's tuple type with the per-element ownership its
        declared type cannot spell (a literal-bound owning / mixed slot):
        the frame layout's effective type."""
        rec = self.binding(name)
        return rec.effective_type if rec.frame_class is not None else None

    @property
    def may_hoist(self) -> bool:
        """Whether a statement encloses the expression being lowered, so a
        declaration may be hoisted before it -- whatever the immediate use
        grants. Read where a hoisting node is created (`_hoisted`), where a
        select would emplace a slot, and where an optional iterator temp
        is a render choice."""
        return self.placement is SlotPlacement.STATEMENT

    @contextmanager
    def targeting(self, place: 'RootPlacement') -> Iterator[None]:
        """Lower a `with` item's parts knowing where the root its target
        borrows goes (`root_place`)."""
        saved = self.root_place
        self.root_place = place
        try:
            yield
        finally:
            self.root_place = saved

    @contextmanager
    def bounded(self, roots: 'tuple[Hand, ...]') -> Iterator[None]:
        """Lower a position of the statement being lowered whose values
        live as `roots` say (`bound_roots`). Its statement's plan reaches
        every node lowered under it; code outside any statement (a member
        initializer, a default) is planned on entry, with its region's
        facts (`plan_keeps`)."""
        saved = self.bound_roots
        plan = saved.plan
        if plan is EMPTY_PLAN:
            plan = KeepPlan(in_frame=self.frame is not None, crosses=False)
            plan_keeps(plan, roots, self.analyzer)
        else:
            assert all(plan.covers(h.node) for h in roots), (
                "keep plan has no entry for "
                + ", ".join(f"{type(h.node).__name__} at line "
                            f"{getattr(getattr(h.node, 'loc', None), 'line', '?')}"
                            for h in roots if not plan.covers(h.node))
                + f" [{self.analyzer.ctx.module_name}; under "
                + ", ".join(f"{type(h.node).__name__}@"
                            f"{getattr(getattr(h.node, 'loc', None), 'line', '?')}"
                            for h in saved.roots) + "]")
        self.bound_roots = BoundScope(roots, plan)
        try:
            yield
        finally:
            self.bound_roots = saved

    @contextmanager
    def planning(self, roots: 'tuple[Hand, ...]', *,
                 crosses: bool = False,
                 apart: bool = False) -> Iterator[None]:
        """Lower a statement whose values live as `roots` say, with its keep
        plan decided on entry (`plan_keeps`): `crosses`, a suspension of the
        frame falls while its values are needed (`suspension_crossing`);
        `apart`, code that runs apart from the frame's body (a lambda's
        body), whose temporaries no frame holder keeps."""
        saved = self.bound_roots
        plan = KeepPlan(in_frame=self.frame is not None and not apart,
                        crosses=crosses)
        plan_keeps(plan, roots, self.analyzer)
        self.bound_roots = BoundScope(roots, plan)
        try:
            yield
        finally:
            self.bound_roots = saved

    @contextmanager
    def placement_scope(self, placement: SlotPlacement):
        """Lower a region under `placement` (see `SlotPlacement`). A region
        with its own flush point inside a no-flush one (a comprehension's
        loop body) reopens STATEMENT."""
        saved = self.placement
        self.placement = placement
        try:
            yield
        finally:
            self.placement = saved

    @contextmanager
    def moves_only(self, names: AbstractSet[str]):
        """Lower a region whose sinks may move only `names`: a constructor
        member-init (its `handed_over_params` -- the list runs before the
        body, so no local exists yet) or an owned comprehension sink (its
        loop variable, rebound each item; sema never takes a read of an
        outer name there as its last use)."""
        saved = self.move_region
        self.move_region = frozenset(names)
        try:
            yield
        finally:
            self.move_region = saved

    @contextmanager
    def shadow_scope(self, names: AbstractSet[str],
                     declared: 'dict[str, TpyType] | None' = None, *,
                     own_statements: bool = True):
        """For an inner scope (nested def, lambda, comprehension clause)
        binding `names`, strip them from every inherited per-name fact until
        exit; yields `declared` minus `names` as a new dict (None when not
        passed). A scope without statements of its own (`own_statements`
        False: a comprehension, whose filter walrus binds the enclosing
        statement's scope) keeps the statement it is lowered in."""
        names = frozenset(names)
        prescan = self.prescan
        saved_lc = [getattr(self, a) for a in _SHADOWED_LC_STATE]
        saved_prescan = [getattr(prescan, a) for a in _SHADOWED_PRESCAN_FACTS]
        saved_params = self.params
        saved_body_params = self.body_params
        saved_narrow = self.narrow
        saved_receiver = self.self_receiver
        saved_member_self = self.member_self
        saved_stmt_entry = self.stmt_entry
        for a, v in zip(_SHADOWED_LC_STATE, saved_lc):
            setattr(self, a, _without_names(v, names))
        # Prescan facts are rebound, never mutated in place, once the walk
        # starts, so an untouched one can be shared with the inner scope.
        for a, v in zip(_SHADOWED_PRESCAN_FACTS, saved_prescan):
            setattr(prescan, a, _without_names(v, names, shared=True))
        self.params = tuple(p for p in saved_params if p[0] not in names)
        self.body_params = tuple(p for p in saved_body_params if p.name not in names)
        narrow = saved_narrow.snapshot()
        for f in _SHADOWED_NARROW_FACTS:
            setattr(narrow, f, _without_names(getattr(narrow, f), names,
                                              shared=True))
        self.narrow = narrow
        # An inner param spelled `self` is not the method's receiver, nor
        # an enum companion method's member.
        if saved_receiver in names:
            self.self_receiver = None
        if "self" in names:
            self.member_self = False
        # The inner scope's statements are its own (a lambda body has none).
        if own_statements:
            self.stmt_entry = None
        try:
            yield (None if declared is None
                   else _without_names(declared, names))
        finally:
            for a, v in zip(_SHADOWED_LC_STATE, saved_lc):
                setattr(self, a, v)
            for a, v in zip(_SHADOWED_PRESCAN_FACTS, saved_prescan):
                setattr(prescan, a, v)
            self.params = saved_params
            self.body_params = saved_body_params
            self.narrow = saved_narrow
            self.self_receiver = saved_receiver
            self.member_self = saved_member_self
            self.stmt_entry = saved_stmt_entry


class UnpackElem(NamedTuple):
    """A tuple-unpack target's source (`binding_source_sites`): the element
    at its own position, so a repeated name (`a, a = t`) is each of its
    elements."""
    stmt: TpyTupleUnpack
    index: int


class BindingSourceSite(NamedTuple):
    """One binding source of a body (`binding_source_sites`): the name it
    binds, its source, the statement it sits in, whether it is a walrus,
    and its binder -- the walrus node, the with item, else the
    statement."""
    target: str
    source: object
    stmt: object
    is_walrus: bool
    binder: object


def binding_source_sites(body, *, all_binders: bool = False,
                         unpack_targets: bool = False,
                         every_binder_kind: bool = False,
                         skip: 'IdentitySet | None' = None
                         ) -> 'Iterator[BindingSourceSite]':
    """Every binding source in a body, in source order: each initialized
    VarDecl, each assignment to a bare name and each walrus inside a
    statement's own expressions; with `all_binders`, each match capture
    too, its source the subject, and each `with ... as` target, its source
    the with item (the bound value is its `__enter__` result); with
    `unpack_targets`, each tuple-unpack target, its source the element
    it binds (`UnpackElem`); with `every_binder_kind`, each `for`
    variable, its source the iterable, each `except ... as` name, its
    source the handler, and each nested def's name, its source the def. A
    statement in `skip` is left out with its nested ones."""
    for stmt in body:
        if skip is not None and stmt in skip:
            continue
        if isinstance(stmt, TpyVarDecl) and stmt.init is not None:
            yield BindingSourceSite(stmt.name, stmt.init, stmt, False, stmt)
        elif unpack_targets and isinstance(stmt, TpyTupleUnpack):
            for i, name in enumerate(stmt.targets):
                if name is not None:
                    yield BindingSourceSite(name, UnpackElem(stmt, i), stmt,
                                            False, stmt)
        for w in walrus_bindings(stmt):
            if w.binding is not None:
                # A rebinding walrus is its binding statement.
                yield BindingSourceSite(w.target, w.binding.init, stmt,
                                        False, w.binding)
            else:
                yield BindingSourceSite(w.target, w.value, stmt, True, w)
        if all_binders and isinstance(stmt, TpyMatch):
            for case in stmt.cases:
                for cap in iter_capture_bindings(case.pattern):
                    yield BindingSourceSite(cap.name, stmt.subject, stmt,
                                            False, stmt)
        if all_binders and isinstance(stmt, TpyWith):
            for item in stmt.items:
                if item.target is not None:
                    yield BindingSourceSite(item.target, item, stmt, False,
                                            item)
        if every_binder_kind and isinstance(stmt, TpyForEach):
            yield BindingSourceSite(stmt.var, stmt.iterable, stmt, False,
                                    stmt)
        if every_binder_kind and isinstance(stmt, TpyNestedDef):
            yield BindingSourceSite(stmt.func.name, stmt, stmt, False, stmt)
        if every_binder_kind and isinstance(stmt, TpyTry):
            for h in stmt.handlers:
                if h.binding is not None:
                    yield BindingSourceSite(h.binding, h, stmt, False, stmt)
        for sub in stmt.sub_bodies():
            yield from binding_source_sites(sub, all_binders=all_binders,
                                            unpack_targets=unpack_targets,
                                            every_binder_kind=every_binder_kind,
                                            skip=skip)


@dataclass
class _LowerScope:
    """The complete live statement-lowering view.

    Function-wide representation state remains owned by `_LowerCtx`; lexical
    bindings and control position vary per nested body. Keeping both behind
    one carrier keeps lowering as the authoritative sequential walk.
    """
    lc: _LowerCtx
    declared: dict[str, TpyType]
    in_branch: bool = False
    branch_decls_ok: bool = False
    loop_depth: int = 0

    def admission_pointers(self) -> NameFacts:
        """Pointer locals whose statement admission follows pointer rules:
        every pointer binding except the Optional-ptr borrow of a RECORD,
        whose bare-name reads stay bare and reach members through `->` (its
        admissions are the Optional record route's). A container pointee
        derefs at value positions like any other pointer binding
        (`__setitem__((*xs), i, v)`), so it stays under the pointer rules.
        Asked at the statement's entry, before its own declarations."""
        pointers = self.lc.names_with("pointer", prior=True)
        declared = dict(self.declared)
        analyzer = self.lc.analyzer

        def admitted(name: str) -> bool:
            if name not in pointers:
                return False
            opt = _optional_ptr_borrow(declared.get(name), analyzer)
            return opt is None or not _record_class_binding(opt.inner)
        return NameFacts(admitted)

