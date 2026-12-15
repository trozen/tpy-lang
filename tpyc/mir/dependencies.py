"""Possible referents and live dependencies, without lifetime-safety verdicts."""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from ..parse import SourceLocation
from .call_contract import (
    MIRLoanTransfer, MIRResultHolder, MIRStaticLoan, owned_aggregate_result, path_step, return_endpoint_problem,
)
from ..thir.scalar_leaves import (
    UNEXPANDED, MIRClass, holds_loan, stored_members, stored_types, value_class,
)
from ..typesys import NominalType, TpyType, unwrap_readonly
from .place_text import _place
from .liveness import MIRLiveness, MIRPoint
from .nodes import (
    MIRAlias, MIRAssign, MIRCallStmt, MIRStatement, MIRBlockId, MIRBorrow, MIRCall, MIRCompare, MIRConstant,
    MIRConstruct, MIRCopy, MIRFunction, MIRIsAlternative, MIRMove, MIRNot, MIRNotCovered, MIRPlace, MIRRead, MIRSlot,
    MIRSlotId, MIRSlotKind, MIRUnionExtract, MIRIteratorInit, MIRIteratorHasNext, MIRIteratorRead,
    MIRIteratorAdvance, MIRRangeAdvance, MIROp, MIRReturn, MIRStorageInit, MIRSuspend, statement_target, call_place,
    place_walk, view_member, MIRWrap, place_shape, MIRPresentCall, transfer_member,
)
from .value import (
    MIRField, MIRFieldId, MIRHolding, MIRRecordLayout, MIRRecords, MIRShape, MIRValidationError,
    CONTAINER_CLASSES, layout_members, loan_field, no_fields, WRAPPER_CLASSES,
)
from .shapes import (
    REGION_STEPS, MIRContainerElements, MIRContainerStructure, MIRDeref, MIRTupleIndex, MIRUnionPayload,
    Projection, construct_members, member_projection, object_prefix, optional_payload, wrapper_members,
)
from .validate import BlockWorklist, dataflow_order
from .presence import MIRPresence
from .reach import MIRReferent, initializes_region_storage, never_written, origin, parameter_objects, referent_walk
from .region_flow import MIRRegionFlow


class _DependencyRefusal(Exception):
    """A fact the dependency pass cannot establish: the body is not covered."""

    def __init__(self, reason: str, loc: SourceLocation | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.loc = loc


class MIRUnseededLoan(_DependencyRefusal):
    """A record object's stored loan with no entry in the dependency state
    where one is read, carried over, or must be filled (`key` None for a
    fill with no source object): never read as an empty set of origins.
    Raised on a state of `_flow`'s fixpoint (`_Unsettled`) only for a
    condition the state's growth can lift (down-closed): the block then
    publishes nothing and waits; anything else is checked on the settled
    states alone."""

    def __init__(self, key: MIRPlace | None,
                 reason: str = "view member read of an object with no stored loan") -> None:
        super().__init__(reason)
        self.key = key


MIRReferents = Mapping[MIRPlace, frozenset[MIRReferent]]


def seeded_loan(key: MIRPlace) -> MIRReferent:
    """The loan a stored-loan entry of an object the caller reaches holds at
    entry: the caller's own, on any storage outside the body."""
    return MIRReferent(key, external=True, held=True)


@dataclass(frozen=True)
class MIRCallerStore:
    """What a stored-loan entry of an object the caller reaches holds at one
    feasible point: an entry of a parameter's object (`caller_keys`) at
    every point -- an exceptional exit may follow any statement -- or, with
    `result`, an entry of the record an owned-record return hands over, at
    that return."""
    key: MIRPlace
    point: MIRPoint
    loans: frozenset[MIRReferent]
    result: bool = False

    @property
    def escaping(self) -> frozenset[MIRReferent]:
        """The loans of the body's own storage: a store escape."""
        return frozenset(ref for ref in self.loans if not ref.external)


def _referent(ref: MIRReferent) -> str:
    return ("held:" if ref.held else "external:" if ref.external else "storage:") + _place(ref.place)


@dataclass(frozen=True)
class MIRDependencies:
    function: MIRFunction
    referents: Mapping[MIRPoint, MIRReferents]
    active: Mapping[MIRPoint, MIRReferents]
    holders: Mapping[MIRPoint, Mapping[MIRReferent, frozenset[MIRPlace]]]
    entry_active: MIRReferents
    # Each slot's record-object stored-loan entries (`object_keys`), and
    # their union: what `live_holders` reaches through an object.
    objects: Mapping[MIRSlotId, tuple[MIRPlace, ...]]
    stored_loans: frozenset[MIRPlace]
    # The stored-loan entries of objects the caller reaches (`caller_keys`):
    # what the body stores there outlives the body.
    pinned: frozenset[MIRPlace] = frozenset()
    # What those entries, and the returned record's, hold (`caller_stores`):
    # the one source of the summary's transfers and the store escapes.
    caller_stores: tuple[MIRCallerStore, ...] = ()
    # The stored-loan entries each statement replaces rather than joins (a
    # strong write, a whole write of record storage): what they held before
    # the statement is gone after it.
    overwritten: Mapping[MIRPoint, frozenset[MIRPlace]] = MappingProxyType({})
    # What each entry holds at entry (`entry_seed`): a parameter's or a
    # global's own outside object, the caller's loan a parameter's object stores.
    seeds: MIRReferents = MappingProxyType({})
    # The region slots whose one abstract object stands for several
    # activations' records (`_flow`): a live holder still reaches an older
    # one where the slot is initialized again, so its writes join.
    summary_slots: frozenset[MIRSlotId] = frozenset()

    def live(self, state: MIRReferents, live: frozenset[MIRSlotId]) -> dict[MIRPlace, frozenset[MIRReferent]]:
        """`live_entries` of a state of this body."""
        return live_entries(state, live, self.stored_loans, self.pinned)


def wrapper_leaves(place: MIRPlace, shape: MIRShape) -> tuple[MIRPlace, ...]:
    """The dependency leaves of a wrapper at `place`: its members that are
    holders themselves (a pointer at a record); an inert leaf or inline
    storage holds no loan."""
    if shape.cls not in WRAPPER_CLASSES:
        raise MIRValidationError("unknown wrapper layout")
    return tuple(MIRPlace(place.root, (*place.projections, selector))
                 for selector, m in wrapper_members(shape) if m.is_holder)


def _leaves(slot: MIRSlot, slots: Mapping[MIRSlotId, MIRSlot]) -> tuple[MIRPlace, ...]:
    """A slot's dependency leaves: a holder of storage elsewhere is one
    itself, a wrapper's are its holder members; no loan starts, passes
    through or ends at an inert leaf or at owned storage."""
    shape = slot.shape
    if shape.is_holder:
        return (MIRPlace(slot.id),)
    if shape.cls in (MIRClass.TUPLE, MIRClass.OPTIONAL, MIRClass.UNION):
        return wrapper_leaves(MIRPlace(slot.id), shape)
    if shape.is_scalar or shape.is_storage:
        return ()
    raise MIRValidationError("unknown dependency holder kind")


def _rebased(leaf: MIRPlace, wrapper: MIRPlace, source: MIRPlace) -> MIRPlace:
    """The leaf of `source` a copy of it into `wrapper` writes `leaf` from."""
    return MIRPlace(source.root, (*source.projections, *leaf.projections[len(wrapper.projections):]))


def object_keys(slot: MIRSlot, layouts: Mapping[TpyType, MIRRecordLayout]) -> tuple[MIRPlace, ...]:
    """The stored-loan entries of a record object a slot names: owned
    record storage (the body's own object) or a borrowed record parameter
    (the caller's object), one per view member, keyed at the member place --
    through inline record members, whose layouts come with the record's."""
    if slot.shape.is_storage and slot.shape.cls is MIRClass.RECORD:
        return _member_keys(MIRPlace(slot.id), layouts.get(slot.type), layouts)
    if slot.shape.owned_sum or slot.shape.owned_tuple:
        # A record a slot's own tuple or sum stores inline, keyed under the
        # member's place (`t[i].s`, `slot.alternative[k].s`).
        return tuple(key for selector, member in _inline_records(slot.shape)
                     for key in _member_keys(MIRPlace(slot.id, (selector,)), layouts.get(member.type), layouts))
    # Each object a parameter lends is keyed at its origin (`origin`).
    return tuple(key for prefix, lent in parameter_objects(slot)
                 for key in _member_keys(MIRPlace(slot.id, prefix), layouts.get(lent.type), layouts))


def _inline_records(shape: MIRShape) -> tuple[tuple[Projection, MIRShape], ...]:
    """The record members an owned tuple or sum slot stores inline, each with its selector."""
    step = MIRTupleIndex if shape.cls is MIRClass.TUPLE else MIRUnionPayload
    return tuple((step(k), m) for k, m in enumerate(shape.members)
                 if m is not None and m.is_storage and m.cls is MIRClass.RECORD)


def _member_keys(place: MIRPlace, layout: MIRRecordLayout | None, layouts: Mapping[TpyType, MIRRecordLayout],
                 inside: frozenset[TpyType] = frozenset()) -> tuple[MIRPlace, ...]:
    """The stored-loan keys under record storage of `layout` at `place`
    (`_stored_keys`). `inside` holds the records the walk is inside: no
    storage holds itself inline."""
    if layout is None:
        return ()
    if layout.type in inside:
        raise MIRValidationError("record storage holds itself")
    return _stored_keys(place, layout_members(layout), layouts, inside | {layout.type})


def _stored_keys(place: MIRPlace, members: tuple[tuple[object, TpyType], ...],
                 layouts: Mapping[TpyType, MIRRecordLayout], inside: frozenset[TpyType]) -> tuple[MIRPlace, ...]:
    """The stored-loan keys under storage at `place` holding `members`
    (`stored_members`): a view member is one, a record member's (from its
    layout) and a wrapper member's lie under it; a container's elements
    key none."""
    keys: list[MIRPlace] = []
    for selector, member_type in members:
        member = MIRPlace(place.root, (*place.projections, member_projection(selector)))
        cls = value_class(member_type)
        if loan_field(member_type):
            keys.append(member)
        elif cls is MIRClass.RECORD:
            bare = unwrap_readonly(member_type)
            if bare not in layouts:
                raise MIRValidationError("record field needs its layout")
            keys.extend(_member_keys(member, layouts[bare], layouts, inside))
        elif cls in WRAPPER_CLASSES:
            stored = stored_members(member_type, no_fields)
            if stored is UNEXPANDED:
                raise MIRValidationError("unenumerated stored members")
            keys.extend(_stored_keys(member, stored.members, layouts, inside))
    return tuple(keys)


def live_holders(state: MIRReferents, live: frozenset[MIRSlotId],
                 stored_loans: frozenset[MIRPlace]) -> frozenset[MIRPlace]:
    """The state entries live at a point: a holder whose slot is live, and
    a record object's stored loan (one of `stored_loans`) whose object a
    live entry reaches (its referent's place is a prefix of the entry),
    transitively -- never through a literal's static storage
    (`never_written`), whose place names the holder keeping it."""
    reached = {leaf for leaf in state if leaf.root in live}
    objects: dict[MIRSlotId, list[MIRPlace]] = {}
    for leaf in state:
        if leaf in stored_loans and leaf not in reached:
            objects.setdefault(leaf.root, []).append(leaf)
    if not objects:
        return frozenset(reached)
    pending = list(reached)
    while pending:
        for ref in state[pending.pop()]:
            if never_written(ref):
                continue
            prefix = ref.place.projections
            for leaf in objects.get(ref.place.root, ()):
                if leaf not in reached and leaf.projections[:len(prefix)] == prefix:
                    reached.add(leaf)
                    pending.append(leaf)
    return frozenset(reached)


def live_entries(state: MIRReferents, live: frozenset[MIRSlotId], stored_loans: frozenset[MIRPlace],
                 pinned: frozenset[MIRPlace] = frozenset()) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """The state entries live at a point and what each holds: those
    `live_holders` reaches, and the loans the body stored in an object the
    caller reaches (one of `pinned`), live to every exit. The loan such an
    entry was seeded with at entry is the caller's own, which the caller
    checks against its own replacements."""
    reached = live_holders(state, live, stored_loans)
    entries = {leaf: state[leaf] for leaf in reached}
    for key in pinned:
        if key not in reached and key in state:
            stored = state[key] - {seeded_loan(key)}
            if stored:
                entries[key] = stored
    return entries


def caller_keys(fn: MIRFunction, objects: Mapping[MIRSlotId, tuple[MIRPlace, ...]]) -> frozenset[MIRPlace]:
    """The stored-loan entries of the objects a caller reaches: a borrowed
    record parameter's (the constructor's receiver included) and an
    `Own[R]` parameter's storage, which binds the caller's temporary."""
    return frozenset(key for slot in fn.slots if slot.kind is MIRSlotKind.PARAMETER for key in objects[slot.id])


def _coverage(presence: MIRPresence) -> tuple[str, MIRSlotId | None] | None:
    """Why the body is not covered, and the slot the reason names. A field
    path counts where it can be taken: a slot's alias source, or a
    statement a feasible path reaches."""
    fn = presence.function
    slots = {s.id: s for s in fn.slots}
    for slot in fn.slots:
        root = (slot if slot.shape.owns_storage else
                slots[slot.alias_source.root] if slot.alias_source is not None else None)
        if root is not None and root.storage_duration is None:
            return f"missing storage duration for %{root.id.index}", root.id
    places = [s.alias_source for s in fn.slots if s.alias_source is not None]
    for _, stmt in presence.feasible_statements():
        if (target := statement_target(stmt)) is not None:
            places.append(target)
        if not isinstance(stmt, MIRAssign):
            continue
        match stmt.value:
            case MIRBorrow(source=p) | MIRRead(source=p) | MIRCopy(source=p) | MIRUnionExtract(source=p):
                places.append(p)
    graph: dict[NominalType, set[NominalType]] = {}
    for place in places:
        for projection in place.projections:
            if isinstance(projection, MIRField) and value_class(typ := unwrap_readonly(projection.type)) is (
                    MIRClass.RECORD):
                graph.setdefault(projection.id.owner, set()).add(typ)
                graph.setdefault(typ, set())
    degree = {typ: 0 for typ in graph}
    for children in graph.values():
        for typ in children:
            degree[typ] += 1
    pending = [typ for typ, count in degree.items() if count == 0]
    count = 0
    while pending:
        typ = pending.pop()
        count += 1
        for child in graph[typ]:
            degree[child] -= 1
            if degree[child] == 0:
                pending.append(child)
    return ("recursive inline field paths", None) if count != len(graph) else None


class _Unsettled(dict[MIRPlace, frozenset[MIRReferent]]):
    """A dependency state of `_flow`'s fixpoint, which may still grow: an
    absent stored-loan entry reads as empty (`stored_entry`). Only the
    settled states the final pass walks refuse one, so the settled states
    do not depend on the order the blocks are visited in."""

    def __init__(self, state: MIRReferents, stored_loans: frozenset[MIRPlace]) -> None:
        super().__init__(state)
        self.stored_loans = stored_loans


def stored_entry(state: MIRReferents, key: MIRPlace, reason: str,
                 replaced: frozenset[MIRPlace] | None = None) -> frozenset[MIRReferent] | None:
    """What stored-loan entry `key` holds where it is read, joined or
    carried over: an absent entry refuses (`reason`). With `replaced` (the
    entries the layouts track, for a write that replaces the entry
    unread) only an entry outside it refuses. On a state of `_flow`'s
    fixpoint (`_Unsettled`) nothing refuses: an absent entry the layouts
    track reads as empty, and one they do not is None -- empty, and never
    written, so the final pass still refuses it."""
    if isinstance(state, _Unsettled):
        return state.get(key, frozenset() if key in state.stored_loans else None)
    if key not in (state if replaced is None else replaced):
        raise MIRUnseededLoan(key, reason)
    return state.get(key, frozenset())


def member_entries(objects: frozenset[MIRReferent], member: MIRField, state: MIRReferents,
                   reason: str = "view member read of an object with no stored loan"
                   ) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """The stored-loan entry of view member `member` of each record object
    in `objects`, with what it holds (`stored_entry`; an absent one
    refuses with `reason`); one no layout tracks is left out."""
    entries: dict[MIRPlace, frozenset[MIRReferent]] = {}
    for obj in objects:
        key = MIRPlace(obj.place.root, (*obj.place.projections, member))
        if (held := stored_entry(state, key, reason)) is not None:
            entries[key] = held
    return entries


def _stored_loans(refs: frozenset[MIRReferent], member: MIRField, state: MIRReferents) -> frozenset[MIRReferent]:
    """What a view member of each record object in `refs` stores: the
    object's stored-loan entry, set where the object is built (the body's
    own) or seeded at entry (a parameter's)."""
    return frozenset().union(*member_entries(refs, member, state).values())


def _project(refs: frozenset[MIRReferent],
             *projections: Projection) -> frozenset[MIRReferent]:
    return frozenset(MIRReferent(MIRPlace(r.place.root, (*r.place.projections, projection)), r.external)
                     for r in refs for projection in projections)


def _backing(ref: MIRReferent) -> MIRReferent:
    """The storage a view referent's elements region lies in."""
    projections = ref.place.projections
    if projections and isinstance(projections[-1], MIRContainerElements):
        return MIRReferent(MIRPlace(ref.place.root, projections[:-1]), ref.external)
    return ref


def resolve_referents(place: MIRPlace, state: MIRReferents, slots: Mapping[MIRSlotId, MIRSlot],
                      records: Mapping[TpyType, MIRRecordLayout]) -> frozenset[MIRReferent]:
    """Resolve a validated place against the referents at its program point."""
    empty: frozenset[MIRReferent] = frozenset()
    # A global's storage lies outside the body, where a parameter may reach it.
    external = slots[place.root].kind is MIRSlotKind.GLOBAL
    refs = (frozenset({MIRReferent(MIRPlace(place.root), external)})
            if slots[place.root].shape.owns_storage else state.get(MIRPlace(place.root), empty))
    # A container view's referents already are an elements region: a container
    # projection on the view itself names that region, never a region of it --
    # for a view holder reached at any hop, and only for the hop right after it.
    through_view = slots[place.root].shape.container_view_holder
    for index, hop in enumerate(place_walk(place, slots, records).hops):
        match projection := hop.projection:
            case MIRTupleIndex() | MIRUnionPayload() if hop.reached.owns_storage:
                # An inline member is storage under the object that holds it.
                refs = _project(refs, projection)
            case MIRTupleIndex() | MIRUnionPayload():
                # A holder member is a dependency leaf of its own.
                refs = state.get(MIRPlace(place.root, place.projections[:index + 1]), empty)
            case MIRDeref():
                pass
            case MIRField() if loan_field(projection.type):
                # A view member is read whole (`place_info` allows nothing after it).
                refs = _stored_loans(refs, projection, state)
            case MIRContainerStructure() | MIRContainerElements() if through_view:
                pass
            case MIRField() | MIRContainerStructure() | MIRContainerElements():
                refs = _project(refs, projection)
            case _:
                raise MIRValidationError("unknown dependency projection")
        through_view = hop.reached is not None and hop.reached.container_view_holder
    return refs


def strong_write(objects: frozenset[MIRReferent], summary: frozenset[MIRSlotId]) -> bool:
    """Whether a write through a place reaching `objects` replaces their
    stored loans: it reaches exactly one object -- the body's own or one
    outside it (a parameter's, `self`'s, an alias's), since the write lands
    on that object whatever other names it has. A write that may land on
    either of several objects joins, and so does one on a summary slot's
    object (`summary`), which stands for several records."""
    return len(objects) == 1 and not any(obj.place.root in summary for obj in objects)


def _write_entries(objects: frozenset[MIRReferent], loans: Mapping[tuple[MIRField, ...], frozenset[MIRReferent]],
                   state: dict[MIRPlace, frozenset[MIRReferent]], stored_loans: frozenset[MIRPlace],
                   reason: str, summary: frozenset[MIRSlotId]) -> frozenset[MIRPlace]:
    """Each object in `objects` stores `loans` at the entries under it
    (keyed by member path): replaced when the write is strong
    (`strong_write`), else joined, which needs the entry's current loans
    (`stored_entry`, which refuses an absent one with `reason`). A summary
    slot's object (`summary`) takes the strong write joined with what the
    entry held before (`join_older`), the rule of every write into it. One
    left empty is dropped, so a later read of it refuses. Returns
    the entries replaced."""
    strong = strong_write(objects, summary)
    writes: dict[MIRPlace, frozenset[MIRReferent]] = {}
    older: dict[MIRPlace, frozenset[MIRReferent]] = {}
    for obj in objects:
        joins_before = obj.place.root in summary
        for path, stored in loans.items():
            entry = MIRPlace(obj.place.root, (*obj.place.projections, *path))
            held = stored_entry(state, entry, reason, stored_loans if strong or joins_before else None)
            if held is None:
                continue
            if joins_before:
                writes[entry], older[entry] = stored, held
            else:
                writes[entry] = stored if strong else held | stored
    for entry, stored in writes.items():
        if stored:
            state[entry] = stored
        else:
            state.pop(entry, None)
    join_older(state, older)
    return frozenset(writes) if strong else frozenset()


def join_older(state: dict[MIRPlace, frozenset[MIRReferent]], older: Mapping[MIRPlace, frozenset[MIRReferent]]) -> None:
    """After a strong write into a summary slot's object, each touched
    entry joins what it held before (`older`, an absent entry empty): the
    slot's record is the new one or an older one a holder still reaches.
    One left empty is dropped."""
    for key, refs in older.items():
        if joined := state.get(key, frozenset()) | refs:
            state[key] = joined
        else:
            state.pop(key, None)


def store_loan(record: MIRPlace, member: MIRField, loans: frozenset[MIRReferent],
               state: dict[MIRPlace, frozenset[MIRReferent]], slots: Mapping[MIRSlotId, MIRSlot],
               records: Mapping[TpyType, MIRRecordLayout], stored_loans: frozenset[MIRPlace],
               summary: frozenset[MIRSlotId]) -> frozenset[MIRPlace]:
    """A view member of every object `record` may reach rebound to `loans`
    (`_write_entries`): the write may land on any of the objects. Returns
    the entries replaced."""
    objects = resolve_referents(record, state, slots, records)
    if not loans or not objects:
        raise MIRUnseededLoan(None, "view member write with no origin")
    return _write_entries(objects, {(member,): loans}, state, stored_loans,
                          "view member write of an object with no stored loan", summary)


def stored_on_fill(target: MIRSlotId, value: object, state: MIRReferents,
                   slots: Mapping[MIRSlotId, MIRSlot], layouts: Mapping[NominalType, MIRRecordLayout],
                   objects: Mapping[MIRSlotId, tuple[MIRPlace, ...]]) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """The loans a slot's own record storage stores once a whole write
    fills it (`record_fill`), keyed at its stored-loan entries."""
    if not objects[target]:
        return {}
    shape = slots[target].shape
    if shape.owned_sum:
        return _sum_fill(target, shape, value, state, slots, layouts)
    if shape.owned_tuple:
        # A construct's members are filled by `construct_fill`.
        return {}
    return record_fill(MIRPlace(target), slots[target].type, value, state, slots, layouts)


def _sum_fill(target: MIRSlotId, shape: MIRShape, value: object, state: MIRReferents,
              slots: Mapping[MIRSlotId, MIRSlot], layouts: Mapping[NominalType, MIRRecordLayout]
              ) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """The loans an owned sum slot stores once a whole write selects an
    alternative. A wrap is a one-member construct: the selected payload
    takes what its operand's object stores (`member_fill`). A whole copy or
    move carries the source's entries alternative by alternative, only
    where the source holds some (an empty source stores none). The root
    write replaces every entry of the slot, so any other alternative's
    entries end with it."""
    empty: frozenset[MIRReferent] = frozenset()
    match value:
        case MIRWrap(alternative=alternative, source=source) if source is not None:
            member = shape.members[alternative]
            if member is None or not member.is_storage:
                return {}
            return member_fill(MIRPlace(target, (MIRUnionPayload(alternative),)), member, source, state, slots,
                               layouts)
        case MIRCopy() | MIRMove():
            source = value.source if isinstance(value, MIRCopy) else MIRPlace(value.source)
            # A pointer member's payload is the object it points at.
            through = () if slots[source.root].shape.owns_storage else (MIRDeref(),)
            filled: dict[MIRPlace, frozenset[MIRReferent]] = {}
            for selector, member in _inline_records(shape):
                at = MIRPlace(target, (selector,))
                for key in _member_keys(at, layouts.get(member.type), layouts):
                    entry = MIRPlace(source.root, (*source.projections, selector, *through, *key.projections[1:]))
                    loans = (state.get(entry, empty) if not through
                             else resolve_referents(entry, state, slots, layouts))
                    if loans:
                        filled[key] = loans
            return filled
    return {}


def record_fill(place: MIRPlace, typ: NominalType, value: object, state: MIRReferents,
                slots: Mapping[MIRSlotId, MIRSlot], layouts: Mapping[NominalType, MIRRecordLayout]
                ) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """The loans record storage of type `typ` stores once a whole write
    fills it, keyed under `place` at each of its view members (through
    inline record members): a copy or a move carries the source object's
    stored loans over; a call's owned result -- a construction's included --
    stores what the callee's result transfers name. Read off the state
    before the write."""
    keys = {key: key.projections[len(place.projections):]
            for key in _member_keys(place, layouts.get(typ), layouts)}
    if not keys:
        return {}
    match value:
        case MIRCopy(source=source):
            # A source place reaching several objects carries the union of their loans.
            return {key: resolve_referents(MIRPlace(source.root, (*source.projections, *path)), state, slots, layouts)
                    for key, path in keys.items()}
        case MIRMove(source=source):
            reason = "record move of an object with no stored loan"
            return {key: stored_entry(state, MIRPlace(source, path), reason) or frozenset()
                    for key, path in keys.items()}
        case MIRPresentCall(call=call, effects=effects) if effects.transfers:
            # An owned record result holds exactly the loans its transfers name.
            filled: dict[MIRPlace, frozenset[MIRReferent]] = {}
            for key, path in keys.items():
                loans = frozenset().union(*(
                    transfer_loans(call, t, key, state, slots, layouts) for t in effects.transfers
                    if isinstance(t.holder, MIRResultHolder) and tuple(map(path_step, t.path)) == path))
                if not loans:
                    raise MIRUnseededLoan(key, "record storage filled with no stored loan")
                filled[key] = loans
            return filled
    # Any other value stores loans no fact names.
    raise MIRUnseededLoan(None, "record storage filled with no stored loan")


def construct_fill(place: MIRPlace, target: MIRShape, fields: tuple[MIRSlotId, ...], state: MIRReferents,
                   slots: Mapping[MIRSlotId, MIRSlot], layouts: MIRRecords) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """What a construct of a value of shape `target` at `place` holds, member
    by member (`construct_members`): member i takes operand i's state -- a
    holder member (a view member, a tuple's pointer) the loan its operand
    holds, at the member's place; a storage member the loans its operand's
    object stores (a holder's referent, or storage handed over), at each
    stored-loan entry under the member's place. Read off the state before
    the write."""
    empty: frozenset[MIRReferent] = frozenset()
    filled: dict[MIRPlace, frozenset[MIRReferent]] = {}
    for (projection, member), operand in zip(construct_members(target, layouts), fields):
        at = MIRPlace(place.root, (*place.projections, projection))
        if member.is_holder:
            filled[at] = state.get(MIRPlace(operand), empty)
            continue
        filled.update(member_fill(at, member, MIRPlace(operand, object_prefix(slots[operand].shape)), state, slots,
                                  layouts))
    return filled


def member_fill(at: MIRPlace, member: MIRShape, source: MIRPlace, state: MIRReferents,
                slots: Mapping[MIRSlotId, MIRSlot], layouts: MIRRecords) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """What a storage member at `at` stores once the object at `source`
    moves in: the loans that object stores, at each stored-loan entry
    under `at` (`temp.<path>` rebased to `at.<path>`)."""
    return {key: resolve_referents(MIRPlace(source.root, (*source.projections, *key.projections[len(at.projections):])),
                                   state, slots, layouts)
            for key in _member_keys(at, layouts.get(member.type), layouts)}


def written_record(place: MIRPlace, slots: Mapping[MIRSlotId, MIRSlot],
                   records: Mapping[TpyType, MIRRecordLayout]) -> NominalType | None:
    """The loan-holding record a write through `place` replaces whole --
    what a holder points at, an inline member, an optional's payload -- or
    None when no stored loan lies under the place (no type on the way holds
    one; a container's elements by its element types, since a view of them
    holds a loan its elements need not). A loan-holding value under any
    other place (an element, a tuple member, a union payload, a wrapper
    member) refuses: no entry keys it."""
    walked = place_walk(place, slots, records)
    for hop in walked.hops:
        typ = hop.holder.type
        match hop.projection:
            case MIRContainerStructure() | MIRContainerElements():
                # Not `storage_shape`: an element place MIR does not
                # model (a nested container) still holds no loan.
                members = stored_types(typ, no_fields) if value_class(typ) in CONTAINER_CLASSES else UNEXPANDED
                if members is not UNEXPANDED and not any(holds_loan(m) for m in members):
                    return None
                raise _DependencyRefusal("loan-holding write under an unmodeled place")
        # UNKNOWN reads as no loan, as everywhere in MIR (`holds_loan`): a
        # record with a view member beside an undecided one has no layout.
        if not holds_loan(typ):
            return None
        if not (isinstance(hop.projection, (MIRDeref, MIRField))
                or optional_payload(hop.holder.cls, hop.projection)
                or isinstance(hop.projection, (MIRTupleIndex, MIRUnionPayload)) and hop.holder.owns_storage
                and hop.reached.is_storage):
            raise _DependencyRefusal("loan-holding write under an unmodeled place")
    end = walked.end
    if not holds_loan(end.type):
        return None
    if end.cls is not MIRClass.RECORD:
        raise _DependencyRefusal("loan-holding write under an unmodeled place")
    return end.type


def fill_through(target: MIRPlace, typ: NominalType, value: object, state: dict[MIRPlace, frozenset[MIRReferent]],
                 slots: Mapping[MIRSlotId, MIRSlot], layouts: Mapping[NominalType, MIRRecordLayout],
                 stored_loans: frozenset[MIRPlace], summary: frozenset[MIRSlotId]) -> frozenset[MIRPlace]:
    """A record of type `typ` written whole through a place (an in-place
    reseat through its holder, a member replaced in place): each object
    the place may reach stores the written record's loans (`record_fill`),
    replacing what it stored when the place reaches exactly one object,
    else joining it (the write lands on one of them) -- `store_loan`'s
    rule, member by member (`_write_entries`). Returns the entries
    replaced."""
    filled = record_fill(MIRPlace(target.root), typ, value, state, slots, layouts)
    if not filled:
        return frozenset()
    objects = resolve_referents(target, state, slots, layouts)
    if not objects:
        raise MIRUnseededLoan(None, "record write into no object")
    return _write_entries(objects, {key.projections: loans for key, loans in filled.items()}, state,
                          stored_loans, "record write into an object with no stored loan", summary)


def transfer_loans(call: MIRCall, transfer: MIRLoanTransfer, key: MIRPlace, state: MIRReferents,
                   slots: Mapping[MIRSlotId, MIRSlot],
                   records: Mapping[TpyType, MIRRecordLayout]) -> frozenset[MIRReferent]:
    """The caller's loans a transfer's source names at a call: a literal's
    static storage, or what the source argument's place (`call_place`)
    holds -- a view's or a lent owned leaf's referents, or the loan a view
    member of its object stores. `transfer` is one of the call's present
    effects (`MIRPresentCall`)."""
    if isinstance(transfer.source, MIRStaticLoan):
        return frozenset({MIRReferent(key, external=True, static=True)})
    loans = resolve_referents(call_place(call, transfer.source, transfer.source_path, slots), state, slots, records)
    # Upward-closed in the destination (only a tracked entry reaches here):
    # only the settled states decide it.
    if not loans and not isinstance(state, _Unsettled):
        raise MIRUnseededLoan(None, "call transfer with no origin")
    return loans


def apply_transfers(present: MIRPresentCall, state: dict[MIRPlace, frozenset[MIRReferent]],
                    slots: Mapping[MIRSlotId, MIRSlot], records: Mapping[TpyType, MIRRecordLayout]) -> None:
    """Join each loan a callee may store in an argument's object into that
    object's stored-loan entry, to a fixpoint: one transfer's source may be
    another's holder, and the arguments may be one object."""
    call = present.call
    transfers = sorted((t for t in present.effects.transfers if not isinstance(t.holder, MIRResultHolder)),
                       key=lambda t: (t.holder, len(t.path)))
    changed = True
    while changed:
        changed = False
        for transfer in transfers:
            record, member = transfer_member(call, transfer, slots)
            objects = resolve_referents(record, state, slots, records)
            if not objects:
                raise MIRUnseededLoan(None, "call transfer into no object")
            for key, held in member_entries(objects, member, state,
                                            "call transfer into an object with no stored loan").items():
                joined = held | transfer_loans(call, transfer, key, state, slots, records)
                if joined != held:
                    state[key] = joined
                    changed = True


def resolve_call_returns(present: MIRPresentCall, state: MIRReferents, slots: Mapping[MIRSlotId, MIRSlot],
                         records: Mapping[TpyType, MIRRecordLayout]) -> frozenset[MIRReferent] | None:
    """The caller's origins of a call's borrowed result: each return
    origin's place (`call_place`, its exact path under the argument),
    resolved in sequence like a direct borrow of it, never widened or
    re-projected."""
    call = present.call
    origins: set[MIRReferent] = set()
    for origin in present.effects.returns:
        refs = resolve_referents(call_place(call, origin.parameter, origin.path, slots), state, slots, records)
        if not refs:
            return None
        origins.update(refs)
    return frozenset(origins)


def call_return_problem(present: MIRPresentCall, result: MIRSlot, state: MIRReferents,
                        slots: Mapping[MIRSlotId, MIRSlot], records: Mapping[TpyType, MIRRecordLayout]) -> str | None:
    """Type-check each return origin's place against the holder the result
    fills by the one return endpoint rule (`return_endpoint_problem`, which
    the summary met too), plus what only the caller's arguments answer: a
    container holder of a whole parameter needs a container argument, and
    never one rooted in an elements region (its writes would land under
    that region, where no write of the container reaches). A container
    result at an element endpoint is the element's region, the holder a
    direct `row = rows[i]` binding takes."""
    call = present.call
    for origin in present.effects.returns:
        argument = slots[call.arguments[origin.parameter]]
        place = call_place(call, origin.parameter, origin.path, slots)
        problem = return_endpoint_problem(origin.path, lambda: place_walk(place, slots, records), result.type)
        if problem is not None:
            return problem
        if result.shape.whole_container:
            if not origin.path and not argument.shape.whole_container:
                return "container result of a non-container argument"
            if origin.path and isinstance(origin.path[-1], MIRContainerElements):
                continue
            refs = resolve_referents(place, state, slots, records)
            if any(r.place.projections and isinstance(r.place.projections[-1], REGION_STEPS) for r in refs):
                return "container result rooted in an elements region"
    return None


def _dependencies(presence: MIRPresence, liveness: MIRLiveness, regions: MIRRegionFlow
                  ) -> MIRDependencies | MIRNotCovered:
    """The dependency facts of a body over the presence its preparation
    gives (`prepare.prepare`): every caller reads them from `MIRPrepared`."""
    fn = presence.function
    if liveness.function is not fn:
        raise MIRValidationError("liveness belongs to a different MIR function")
    found = _coverage(presence)
    if found is not None:
        reason, slot = found
        return MIRNotCovered(fn.id, "dependencies", reason, slot=slot)
    slots = {s.id: s for s in fn.slots}
    # A record object's stored loans are entries only where the body
    # reads them: the lowering registers the layout of every record whose
    # view member a read or a lent argument reaches; any other read refuses
    # below (`MIRUnseededLoan`).
    layouts = fn.record_layouts
    objects = {s.id: object_keys(s, layouts) for s in fn.slots}
    stored_loans = frozenset(key for keys in objects.values() for key in keys)
    # A whole write of record storage replaces its holder leaves and its
    # stored loans together.
    leaves = {s.id: _leaves(s, slots) + (objects[s.id] if s.shape.owns_storage else ())
              for s in fn.slots}
    empty: frozenset[MIRReferent] = frozenset()
    present = presence.calls
    pinned = caller_keys(fn, objects)

    def trigger(point: MIRPoint, stmt: MIRStatement, state: MIRReferents) -> MIRSlotId | None:
        """The slot a statement makes a summary slot, read off the state
        before it: one it initializes again (`initializes_region_storage`)
        while some stored-loan entry of its object is live after it -- a
        holder still reaches the older activation's record."""
        # A body with no stored-loan record pays nothing.
        target = statement_target(stmt)
        if target is None or target.projections or not objects[target.root]:
            return None
        sid = initializes_region_storage(stmt, slots)
        if sid is None:
            return None
        live = live_entries(state, liveness.points[MIRPoint(point.block, point.index + 1)] - {sid}, stored_loans,
                            pinned)
        return sid if any(key in live for key in objects[sid]) else None

    def transfer(point: MIRPoint, stmt: MIRStatement, state: dict[MIRPlace, frozenset[MIRReferent]],
                 summary: frozenset[MIRSlotId]) -> frozenset[MIRPlace]:
        """Apply the statement to `state`; the stored-loan entries it
        replaced, as opposed to joined (`MIRDependencies.overwritten`).
        Only a settled state (not `_Unsettled`) checks what an intermediate
        one may still lack."""
        final = not isinstance(state, _Unsettled)
        if isinstance(stmt, MIRStorageInit):
            # A new activation's record begins empty; a summary slot's stands for the older ones too.
            if not stmt.target.projections and stmt.target.root not in summary:
                for key in objects[stmt.target.root]:
                    state.pop(key, None)
            return frozenset()
        if isinstance(stmt, MIRCallStmt):
            apply_transfers(present[point], state, slots, layouts)
        if not isinstance(stmt, MIRAssign):
            return frozenset()
        target = stmt.target
        # A call's value is the call as presence sees it (`MIRPresentCall`).
        value = present[point] if isinstance(stmt.value, MIRCall) else stmt.value
        result: dict[MIRPlace, frozenset[MIRReferent]] = {}
        match value:
            case MIRPresentCall(call=call):
                # What the callee stores in the arguments' objects is in place
                # before its result is resolved or fills storage.
                apply_transfers(value, state, slots, layouts)
                borrowed = call.summary.borrowed_result is not None
                returns = (resolve_call_returns(value, state, slots, layouts)
                           if borrowed or final else None)
                # Only the fixpoint's states are checked: an intermediate one may still lack an origin.
                if final and (problem := "missing call return origin" if returns is None else call_return_problem(
                        value, slots[target.root], state, slots, layouts) if borrowed else None) is not None:
                    raise _DependencyRefusal(problem, stmt.loc)
                if borrowed:
                    result[target] = returns or empty
            case MIRIteratorInit(source=source):
                refs = resolve_referents(MIRPlace(source), state, slots, layouts)
                if slots[source].shape.container_view_holder:
                    refs = frozenset(_backing(r) for r in refs)
                # A cursor depends on its container's shape only (over a view, on that
                # of the storage the view's elements region lies in): an in-place
                # element write leaves the walk valid. The elements it lends are the
                # item read's. A leaf's cursor depends on the leaf's whole storage:
                # its buffer has no member places.
                result[target] = (refs if slots[target.root].shape.leaf_cursor
                                  else _project(refs, MIRContainerStructure()))
            case MIRIteratorAdvance(source=source):
                result[target] = state.get(MIRPlace(source), empty)
            case MIRIteratorRead(source=source):
                if slots[target.root].shape.is_pointer:
                    # The cursor depends on its containers' shapes; the item refers to their elements.
                    walked = frozenset(MIRReferent(MIRPlace(r.place.root, r.place.projections[:-1]), r.external)
                                       for r in state.get(MIRPlace(source), empty)
                                       if r.place.projections
                                       and isinstance(r.place.projections[-1], MIRContainerStructure))
                    assert all(referent_walk(r.place, slots, layouts).end.cls in CONTAINER_CLASSES for r in walked), \
                        "a cursor's [structure] referent lies on a container"
                    result[target] = _project(walked, MIRContainerElements())
            case MIRAlias(source=source):
                result[target] = state.get(MIRPlace(source), empty)
            case MIRBorrow(source=source):
                result[target] = resolve_referents(source, state, slots, layouts)
            case MIRUnionExtract(source=source):
                result[target] = (frozenset({MIRReferent(source)})
                                  if slots[target.root].shape.holding is MIRHolding.ALIAS
                                  else resolve_referents(source, state, slots, layouts))
            case MIRCopy(source=source) if place_shape(target, slots, layouts).cls in WRAPPER_CLASSES:
                # A sum's or a tuple's members: an inline payload source (an
                # Optional record field) is borrowed where it lies; a holder
                # leaf passes its loan on. A record copy keeps its stored
                # loans (`stored_on_fill`), never rebased.
                # Only the holder leaves: an owned target's stored loans are
                # the fill's (`stored_on_fill`).
                result = {leaf: resolve_referents(_rebased(leaf, target, source), state, slots, layouts)
                          for leaf in _leaves(slots[target.root], slots)}
            case MIRConstruct(fields=fields):
                # A tuple's or a container literal's members; a record is built by a call.
                result = construct_fill(target, place_shape(target, slots, layouts), fields, state, slots, layouts)
            case MIRWrap(alternative=alternative, source=source):
                leaf = MIRPlace(target.root, (*target.projections, MIRUnionPayload(alternative)))
                if source is not None and leaf in leaves[target.root]:
                    result[leaf] = state.get(source, empty)
            case MIRConstant() if slots[target.root].shape.is_pointer:
                # A literal's static storage outlives the body and is never written:
                # the holder's own identity names that immortal external origin.
                result[target] = frozenset({MIRReferent(MIRPlace(target.root), external=True, static=True)})
            case (MIRConstant() | MIRRead() | MIRCompare() | MIRNot() | MIROp()
                  | MIRIsAlternative() | MIRConstruct() | MIRCopy() | MIRMove() | MIRIteratorHasNext()
                  | MIRRangeAdvance()):
                pass
            case _:
                raise MIRValidationError("unknown dependency operation")
        if (member := view_member(target)) is not None:
            return store_loan(MIRPlace(target.root, target.projections[:-1]), member, result[target], state, slots,
                              layouts, stored_loans, summary)
        if target.projections and (written := written_record(target, slots, layouts)) is not None:
            # A value that names no stored loan refuses in `record_fill`. A
            # base's constructor fills only the base's members: the record's
            # other entries (another base's loans) stay.
            if isinstance(value, MIRPresentCall) and value.initializes:
                written = value.call.initializes
            return fill_through(target, written, value, state, slots, layouts, stored_loans, summary)
        if target.projections:
            # A write under a projection (a field, an element of a container) is a
            # weak update: it never kills what the root's leaves hold.
            return frozenset()
        result.update(stored_on_fill(target.root, value, state, slots, layouts, objects))
        older = ({key: state[key] for key in objects[target.root] if key in state}
                 if target.root in summary else None)
        for leaf in leaves[target.root]:
            state.pop(leaf, None)
        state.update((leaf, refs) for leaf, refs in result.items() if refs)
        if older is not None:
            join_older(state, older)
            return frozenset()
        # A whole write of record storage replaces every stored loan of the old value.
        return frozenset(leaf for leaf in leaves[target.root] if leaf in stored_loans)

    seed = entry_seed(fn, slots, objects)
    try:
        flow = _flow(presence, liveness, regions, slots, seed, transfer, MappingProxyType(objects), stored_loans,
                     pinned, trigger)
    except _DependencyRefusal as refused:
        return MIRNotCovered(fn.id, "dependencies", refused.reason, refused.loc)
    return replace(flow, caller_stores=caller_stores(presence, flow), seeds=MappingProxyType(seed))


def entry_seed(fn: MIRFunction, slots: Mapping[MIRSlotId, MIRSlot],
               objects: Mapping[MIRSlotId, tuple[MIRPlace, ...]]) -> dict[MIRPlace, frozenset[MIRReferent]]:
    """What each dependency entry holds at the body's entry."""
    # A parameter holder borrows storage outside the body; an owned-leaf
    # global's handle names the global itself (`global:<module>.<name>` by its
    # slot's identity), external but not static, so a loan of it is caller
    # storage. External origins may alias.
    seed = {leaf: frozenset({MIRReferent(origin(leaf, slots).place, external=True)})
            for slot in fn.slots if slot.kind in (MIRSlotKind.PARAMETER, MIRSlotKind.GLOBAL)
            for leaf in _leaves(slot, slots)}
    # The loans the object of a borrowed record parameter, or of one handed
    # over as `Own[R]`, stores at entry are the caller's: any storage
    # outside the body.
    seed.update((key, frozenset({seeded_loan(key)}))
                for slot in fn.slots if slot.kind is MIRSlotKind.PARAMETER for key in objects[slot.id])
    return seed


@dataclass(frozen=True)
class MIRSuspensionLoans:
    """The loans into storage a caller reaches that the entries live
    across one suspension (`suspension`) hold, apart from the one each
    entry was seeded with: what the caller may invalidate between two steps
    while the body still uses it."""
    point: MIRPoint
    loans: Mapping[MIRPlace, frozenset[MIRReferent]]


def _caller_storage(ref: MIRReferent, pinned: frozenset[MIRPlace]) -> bool:
    """Storage a caller reaches: outside the body (a literal's immortal
    storage is no one's), or inside an object a parameter lends."""
    if ref.external:
        return not never_written(ref)
    return any(ref.place.lies_under(key) for key in pinned)


def suspension_loans(presence: MIRPresence, dependencies: MIRDependencies) -> tuple[MIRSuspensionLoans, ...]:
    """At each feasible suspension, the loans of caller storage the
    entries live across it hold (`MIRSuspensionLoans`): a capture holding
    its own object is none, a cursor or alias into it, or a loan the body
    stored in a parameter's object, is. Empty for a body that never
    suspends."""
    found: list[MIRSuspensionLoans] = []
    for point, stmt in presence.feasible_statements():
        if not isinstance(stmt, MIRSuspend):
            continue
        # What lives past the suspension is held across it; the suspension writes nothing.
        after = dependencies.active[MIRPoint(point.block, point.index + 1)]
        loans = {entry: held for entry, refs in after.items()
                 if (held := frozenset(ref for ref in refs - dependencies.seeds.get(entry, frozenset())
                                       if _caller_storage(ref, dependencies.pinned)))}
        if loans:
            found.append(MIRSuspensionLoans(point, MappingProxyType(loans)))
    return tuple(found)


def feasible_returns(presence: MIRPresence, dependencies: MIRDependencies
                     ) -> Iterator[tuple[MIRPoint, MIRReturn, MIRReferents]]:
    """Each return on a feasible path with its dependency state."""
    for block in presence.feasible_blocks():
        if isinstance(block.terminator, MIRReturn):
            point = MIRPoint(block.id, len(block.statements))
            yield point, block.terminator, dependencies.referents[point]


def caller_stores(presence: MIRPresence, dependencies: MIRDependencies) -> tuple[MIRCallerStore, ...]:
    """The loans the body may store in objects the caller reaches, at each
    feasible point: each `pinned` entry, and at each return of an owned
    record the returned slot's entries (`MIRCallerStore`). The summary
    publishes them as transfers, the storage evidence reports a loan of the
    body's own storage among them as a store escape."""
    keys = sorted(dependencies.pinned, key=_place)
    stores: list[MIRCallerStore] = []
    for point in presence.points:
        state = dependencies.referents[point]
        stores.extend(MIRCallerStore(key, point, state[key]) for key in keys if state.get(key))
    if owned_aggregate_result(presence.function.return_type) is not None:
        for point, term, state in feasible_returns(presence, dependencies):
            if term.value is not None:
                stores.extend(MIRCallerStore(key, point, state[key], result=True)
                              for key in dependencies.objects[term.value] if state.get(key))
    return tuple(stores)


Transfer = Callable[[MIRPoint, MIRStatement, dict[MIRPlace, frozenset[MIRReferent]], frozenset[MIRSlotId]],
                    frozenset[MIRPlace]]
Trigger = Callable[[MIRPoint, MIRStatement, MIRReferents], MIRSlotId | None]


def _carry(state: MIRReferents, reset: frozenset[MIRSlotId], stored_loans: frozenset[MIRPlace]) -> MIRReferents:
    """What a block's exit state carries over an edge resetting `reset`: a
    reset slot's holder leaves die with it; a record object's stored loans
    stay, since a holder that outlives the region may still reach it."""
    return {leaf: refs for leaf, refs in state.items() if leaf.root not in reset or leaf in stored_loans}


def _flow(presence: MIRPresence, liveness: MIRLiveness, regions: MIRRegionFlow, slots: Mapping[MIRSlotId, MIRSlot],
          seed: dict[MIRPlace, frozenset[MIRReferent]], transfer: Transfer,
          objects: Mapping[MIRSlotId, tuple[MIRPlace, ...]], stored_loans: frozenset[MIRPlace],
          pinned: frozenset[MIRPlace] = frozenset(), trigger: Trigger | None = None) -> MIRDependencies:
    """The dependency states to a fixpoint, then each point's facts in a
    final pass on the settled states (a plain state, not `_Unsettled`).
    Only the edges presence admits carry state (`MIRPresence.feasible_edges`):
    a block no feasible path reaches has none.

    The summary slots (`trigger`) are frozen during a fixpoint: the slots a
    completed block visit finds join between fixpoints, and the fixpoint is
    solved again from the entry while the set grows, so the published facts
    are the least fixpoint of the least set that reproduces itself, in any
    visit order. At most |S| + 1 fixpoints run; S is non-empty only in a
    body with a scope_end conflict on the slot."""
    fn = presence.function
    blocks = {b.id: b for b in fn.blocks}
    summary: frozenset[MIRSlotId] = frozenset()
    while True:
        incoming: dict[MIRBlockId, dict[MIRPlace, frozenset[MIRReferent]]] = {fn.entry: seed.copy()}
        work = BlockWorklist(dataflow_order(fn), (fn.entry,))
        # The blocks whose last visit stopped at an unseeded loan, by it.
        unseeded: dict[MIRBlockId, MIRUnseededLoan] = {}
        found: set[MIRSlotId] = set()
        while work:
            bid = work.pop()
            state = _Unsettled(incoming[bid], stored_loans)
            block = blocks[bid]
            visit: set[MIRSlotId] = set()
            try:
                for index, stmt in enumerate(block.statements):
                    point = MIRPoint(bid, index)
                    if trigger is not None and (sid := trigger(point, stmt, state)) is not None:
                        visit.add(sid)
                    transfer(point, stmt, state, summary)
            except MIRUnseededLoan as stopped:
                # The incoming state may still grow (another entry, a later pass
                # round a loop), and the block is revisited when it does.
                unseeded[bid] = stopped
                continue
            unseeded.pop(bid, None)
            found |= visit
            for edge, dest in presence.feasible_edges(block):
                changed = dest not in incoming
                joined = incoming.setdefault(dest, {})
                for leaf, refs in _carry(state, regions.edges[edge].reset, stored_loans).items():
                    merged = joined.get(leaf, frozenset()) | refs
                    if merged != joined.get(leaf, frozenset()):
                        joined[leaf] = merged
                        changed = True
                if changed:
                    work.push(dest)
        if found <= summary:
            break
        summary |= found

    points: dict[MIRPoint, MIRReferents] = {}
    active: dict[MIRPoint, MIRReferents] = {}
    holders: dict[MIRPoint, Mapping[MIRReferent, frozenset[MIRPlace]]] = {}
    overwritten: dict[MIRPoint, frozenset[MIRPlace]] = {}
    late: set[MIRSlotId] = set()
    for block in presence.feasible_blocks():
        if block.id not in incoming:
            # Only a block the settled states still stop at leaves a
            # successor without state; the final pass refuses the body at
            # the first statement that stays unseeded, in body order.
            assert unseeded, "feasible block without dependency state"
            continue
        state = incoming[block.id].copy()
        for index in range(len(block.statements) + 1):
            point = MIRPoint(block.id, index)
            points[point] = MappingProxyType(state.copy())
            live = live_entries(state, liveness.points[point], stored_loans, pinned)
            active[point] = MappingProxyType(live)
            inverse: dict[MIRReferent, set[MIRPlace]] = {}
            for leaf, refs in live.items():
                for ref in refs:
                    inverse.setdefault(ref, set()).add(leaf)
            holders[point] = MappingProxyType({ref: frozenset(owners) for ref, owners in inverse.items()})
            if index < len(block.statements):
                stmt = block.statements[index]
                if trigger is not None and (sid := trigger(point, stmt, state)) is not None and sid not in summary:
                    late.add(sid)
                if replaced := transfer(point, stmt, state, summary):
                    overwritten[point] = replaced
        for edge, dest in presence.feasible_edges(block):
            settled = incoming.get(dest)
            if settled is None:
                if unseeded:
                    continue
                raise MIRValidationError("dependency state not settled on an edge")
            if not _settled_edge(_carry(state, regions.edges[edge].reset, stored_loans), settled):
                raise MIRValidationError("dependency state not settled on an edge")
    if unseeded:
        # The final pass read every stopped block's settled state without
        # refusing: its refusal at the last visit stands.
        raise next(unseeded[b.id] for b in fn.blocks if b.id in unseeded)
    if late:
        raise MIRValidationError("summary slot found only in the final pass")
    entry = MappingProxyType(live_entries(incoming[fn.entry], liveness.entry_live, stored_loans, pinned))
    return MIRDependencies(fn, MappingProxyType(points), MappingProxyType(active), MappingProxyType(holders), entry,
                           objects, stored_loans, pinned, overwritten=MappingProxyType(overwritten),
                           summary_slots=summary)


def _settled_edge(carried: MIRReferents, settled: MIRReferents) -> bool:
    """Whether what a block's settled exit carries over an edge is
    contained in the edge's settled destination: the published states are
    closed under the transfer (a post-fixpoint; leastness follows from the
    fixpoint's monotone ascent from the entry)."""
    return all(refs <= settled.get(leaf, frozenset()) for leaf, refs in carried.items())


def dump_dependencies(result: MIRDependencies | MIRNotCovered) -> str:
    if isinstance(result, MIRNotCovered):
        return f"dependencies not covered: {result.reason}\n"

    def format_refs(refs: MIRReferents) -> str:
        return "; ".join(f"{_place(leaf)} -> {{" + ", ".join(sorted(_referent(ref) for ref in values)) + "}"
            for leaf, values in sorted(refs.items(), key=lambda item: _place(item[0]))) or "{}"

    lines = ["dependencies (external origins may alias; no safety verdict)",
             "  entry active: " + format_refs(result.entry_active)]
    if result.summary_slots:
        lines.append("  summary slots: " + ", ".join(f"%{sid.index}" for sid in
                                                      sorted(result.summary_slots, key=lambda sid: sid.index)))
    for point, refs in result.referents.items():
        lines.append(f"  bb{point.block.index} before {point.index}: {format_refs(refs)}")
        lines.append("    active: " + format_refs(result.active[point]))
    return "\n".join(lines) + "\n"


def dump_suspensions(result: tuple[MIRSuspensionLoans, ...] | MIRNotCovered) -> str:
    if isinstance(result, MIRNotCovered):
        return f"suspensions not covered: {result.reason}\n"
    lines = ["suspensions (loans of caller storage held across each suspension)"]
    for held in result:
        loans = "; ".join(f"{_place(entry)} -> {{" + ", ".join(sorted(_referent(ref) for ref in refs)) + "}"
                          for entry, refs in sorted(held.loans.items(), key=lambda item: _place(item[0])))
        lines.append(f"  bb{held.point.block.index} at {held.point.index}: {loans}")
    if not result:
        lines.append("  none")
    return "\n".join(lines) + "\n"
