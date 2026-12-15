"""Finite payload-selection facts and boolean implications over mutable holders."""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from enum import Enum, auto
from types import MappingProxyType

from ..thir.scalar_leaves import MIRClass
from ..typesys import BOOL
from .coverage import call_write_places
from .nodes import (
    MIRStatement, MIRStorageInit, MIRBlock, MIRBlockId, MIRBorrow, MIRBranch, MIRConstant, MIRCopy, MIRFunction,
    MIRGoto,
    statement_call, statement_target, MIRSlot, MIRNot, MIRPlace, MIRPoint, MIRRead, MIRSlotId, MIREdge, MIRReturn,
    MIRAssign, MIRIsAlternative, initialized_places,
    MIRUnionExtract, MIRIteratorInit, MIRIteratorHasNext, MIRIteratorRead, MIRIteratorAdvance, place_shape, MIRWrap,
    MIRCall, MIRPresentCall, MIRSuspend, MIRSlotKind, call_place, present_effects, named_slots,
)
from .value import MIRHolding, MIRRecords, SUM_CLASSES
from .shapes import MIRUnionPayload
from .region_flow import MIRRegionFlow, outgoing_edges
from .validate import BlockWorklist, body_may_raise, dataflow_order, resets_root_selection
from .reach import MIRReferent, declared_containment, reaches, replacement_events, written_selection

# Keyed by the wrapper's place (an iterator's by its slot's place).
Facts = frozenset[tuple[MIRPlace, frozenset[int]]]
# None means this boolean outcome is impossible, not that its facts are unknown.
Outcomes = tuple[Facts | None, Facts | None]
EMPTY: Facts = frozenset()


class MIRPresenceIssueKind(Enum):
    SELECTION = auto()
    FRESHNESS = auto()


@dataclass(frozen=True)
class MIRPresenceIssue:
    point: MIRPoint
    kind: MIRPresenceIssueKind
    message: str


def present_call(call: MIRCall, present: 'Facts', slots: Mapping[MIRSlotId, MIRSlot],
                 initializes: tuple[MIRPlace, ...] = ()) -> MIRPresentCall:
    """`call` under the selections `present` proves before it: a sum
    argument's alternatives outside its possible ones (an absent
    Optional's payload, a narrowed union's other members) lend nothing, so
    its effects are the summary's less what they reach (`present_effects`),
    and its writes are those effects' places, resolved once
    (`call_write_places`). No fact, or an empty one, excludes nothing."""
    facts = dict(present)
    excluded: dict[int, frozenset[int]] = {}
    for i, arg in enumerate(call.arguments):
        possible = facts.get(MIRPlace(arg))
        if slots[arg].shape.cls in SUM_CLASSES and possible:
            excluded[i] = frozenset(range(len(slots[arg].shape.members))) - possible
    effects = present_effects(call.summary, excluded)
    stored = frozenset((call_place(call, entry.parameter, entry.path, slots), entry.outcome)
                       for entry in effects.stored)
    return MIRPresentCall(call, effects, call_write_places(call, effects, slots), initializes, stored)


@dataclass(frozen=True)
class MIRPresence:
    function: MIRFunction
    # Absent points are infeasible; absent places at a point have their full domain.
    points: Mapping[MIRPoint, Facts]
    domains: Mapping[MIRPlace, frozenset[int]]
    issues: tuple[MIRPresenceIssue, ...]
    edges: Mapping[MIREdge, Facts]
    # Every call as presence sees it (`present_call`), at its feasible point.
    calls: Mapping[MIRPoint, MIRPresentCall] = MappingProxyType({})

    def feasible(self, edge: MIREdge) -> bool:
        """Whether some path presence admits takes `edge`; a body exit
        (a return's edge) included."""
        return edge in self.edges

    def feasible_edges(self, block: MIRBlock) -> tuple[tuple[MIREdge, MIRBlockId], ...]:
        """The block's feasible outgoing edges into another block, each
        with its target: the edges every dataflow over the body follows."""
        return tuple((edge, target) for edge, target in outgoing_edges(block.id, block.terminator)
                     if target is not None and self.feasible(edge))

    def feasible_blocks(self) -> Iterator[MIRBlock]:
        """The body's blocks some feasible path enters, in body order:
        feasibility is per block, so a block's entry point decides it. The
        code every pass after presence reads; code no feasible path reaches
        writes, reads and calls nothing."""
        return (block for block in self.function.blocks if MIRPoint(block.id, 0) in self.points)

    def feasible_statements(self) -> Iterator[tuple[MIRPoint, MIRStatement]]:
        """Each statement of a feasible block (`feasible_blocks`) at its point."""
        for block in self.feasible_blocks():
            for index, stmt in enumerate(block.statements):
                yield MIRPoint(block.id, index), stmt

    @cached_property
    def may_raise(self) -> bool:
        """Whether a statement a feasible path runs may exit the body by
        exception (`body_may_raise` over `feasible_blocks`): what the
        summary and the verdict publish. `MIRFunction.exceptional_exits`
        stays the whole body's, which the validator pins."""
        fn = self.function
        return body_may_raise(tuple(self.feasible_blocks()), {s.id: s for s in fn.slots}, fn.record_layouts)

    @cached_property
    def feasible_slots(self) -> frozenset[MIRSlotId]:
        """The slots code a feasible path runs names -- a statement or a
        terminator of a feasible block -- with the parameters, bound before
        entry, and the storage each such alias stands for: a slot only dead
        code names holds nothing on any run."""
        fn = self.function
        return named_slots(self.feasible_blocks(), {s.id: s for s in fn.slots},
                           (s.id for s in fn.slots if s.kind is MIRSlotKind.PARAMETER))


@dataclass(eq=True)
class _State:
    present: Facts = EMPTY
    conditions: dict[MIRSlotId, Outcomes] = field(default_factory=dict)
    valid_aliases: frozenset[MIRSlotId] = frozenset()


def _combine(left: Facts, right: Facts | None) -> Facts | None:
    if right is None:
        return None
    result = dict(left)
    for place, alternatives in right:
        result[place] = result.get(place, alternatives) & alternatives
        if not result[place]:
            return None
    return frozenset(result.items())


def _wrapper(payload: MIRPlace) -> MIRPlace:
    """The place of the wrapper a payload projection selects from."""
    return MIRPlace(payload.root, payload.projections[:-1])


def _outcome(state: _State, slot: MIRSlotId, truth: bool) -> Facts | None:
    return _combine(state.present, state.conditions.get(slot, (EMPTY, EMPTY))[int(truth)])


def _remember(conditions: dict[MIRSlotId, Outcomes], slot: MIRSlotId,
              outcomes: Outcomes, present: Facts) -> None:
    # Unconditional facts belong to the state, not to every boolean temporary.
    reduced = tuple(None if facts is None else facts - present for facts in outcomes)
    if reduced == (EMPTY, EMPTY):
        conditions.pop(slot, None)
    else:
        conditions[slot] = (reduced[0], reduced[1])


def _join_facts(facts: list[Facts]) -> Facts:
    maps = [dict(f) for f in facts]
    common = set.intersection(*(set(m) for m in maps))
    return frozenset((place, frozenset.union(*(m[place] for m in maps))) for place in common)


def _join(states: list[_State]) -> _State:
    present = _join_facts([s.present for s in states])
    conditions: dict[MIRSlotId, Outcomes] = {}
    for slot in set().union(*(s.conditions.keys() for s in states)):
        outcomes: list[Facts | None] = []
        for truth in (False, True):
            possible = [facts for s in states if (facts := _outcome(s, slot, truth)) is not None]
            outcomes.append(_join_facts(possible) if possible else None)
        _remember(conditions, slot, (outcomes[0], outcomes[1]), present)
    return _State(present, conditions, frozenset.intersection(*(s.valid_aliases for s in states)))


# The referents a place resolves to before the statement at a point; None
# when no referent state is known there.
Resolve = Callable[[MIRPoint, MIRPlace], frozenset[MIRReferent] | None]
Kill = Callable[[_State, MIRStatement], _State]


def _kill_field_facts(state: _State, stmt: MIRStatement, point: MIRPoint, slots: Mapping[MIRSlotId, MIRSlot],
                      layouts: MIRRecords, resolve: Resolve) -> _State:
    """A selection on a wrapper field (a projected place) dies where the
    statement retargets its place -- a write of the place or of a prefix
    of it under its root (`MIRPlace.lies_under`): which object the place names changes,
    not a reach question -- or where storage the statement replaces
    (`replacement_events`, a call's writes as this state sees the call)
    reaches the
    wrapper's storage: `reaches` over the referents of both, across
    distinct external origins by `declared_containment`. Fail closed: a
    statement whose write fact is missing, a written place or the wrapper
    with no known or no resolved referents kills. A suspension kills
    every one: the caller runs there. A root wrapper's
    selection follows its own writes in `_transfer`."""
    facts = [f for f in state.present if f[0].projections] + [
        f for outcomes in state.conditions.values() for found in outcomes if found is not None
        for f in found if f[0].projections]
    if not facts:
        return state
    target = statement_target(stmt)
    call = statement_call(stmt)
    selection = dict(state.present)
    # Code outside the body runs at a suspension and may write any field it
    # reaches; only the body's own slots are out of its reach.
    suspends = isinstance(stmt, MIRSuspend)
    events = None if suspends else replacement_events(
        stmt, present_call(call, state.present, slots).writes if call is not None else (), selection.get, slots)
    written = None if events is None else [(event.place, resolve(point, event.place)) for event in events]

    def dead(fact_place: MIRPlace) -> bool:
        # A root fact (an Optional slot, an iterator) is the slot's own and
        # follows its own assignments, never a field write's reach.
        if not fact_place.projections:
            return False
        if suspends:
            return True
        if target is not None and fact_place.lies_under(target):
            return True
        if written is None:
            return True
        if not written:
            return False
        wrapper = resolve(point, fact_place)
        if not wrapper:
            return True
        for place, refs in written:
            if not refs:
                return True
            distinct = declared_containment(place, fact_place, slots, layouts)
            if any(reaches(w, t, distinct) for w in refs for t in wrapper):
                return True
        return False

    if not any(dead(f[0]) for f in facts):
        return state
    present = frozenset(f for f in state.present if not dead(f[0]))
    conditions: dict[MIRSlotId, Outcomes] = {}
    for slot, outcomes in state.conditions.items():
        kept = tuple(None if facts is None else frozenset(f for f in facts if not dead(f[0])) for facts in outcomes)
        _remember(conditions, slot, (kept[0], kept[1]), present)
    return _State(present, conditions, state.valid_aliases)


def _transfer(state: _State, stmt: MIRStatement, booleans: set[MIRSlotId],
              domains: dict[MIRPlace, frozenset[int]] | None = None,
              aliases: dict[MIRPlace, frozenset[MIRSlotId]] | None = None,
              slots: Mapping[MIRSlotId, MIRSlot] | None = None,
              layouts: MIRRecords | None = None, kill: Kill | None = None, fields: bool = True) -> _State:
    """One statement's effect on the selections. Without `fields`, no
    selection on a projected place is recorded (a whole field write, a
    tested field); `kill` ends the field selections a write may reach."""
    # A copy reads its source before the write lands: the source's
    # selection is the incoming one, never what the write's kill leaves.
    incoming = dict(state.present).get
    if kill is not None:
        state = kill(state, stmt)
    place = statement_target(stmt)
    if place is None:
        return state
    if place.projections:
        if not fields:
            return state
        # A wrapper field written whole selects what its value selects.
        if (isinstance(stmt, MIRAssign) and isinstance(stmt.value, (MIRWrap, MIRCopy))
                and slots is not None
                and place_shape(place, slots, layouts).cls in SUM_CLASSES):
            known = written_selection(stmt.value, incoming)
            if known is not None:
                return _State(state.present | {(place, known)}, state.conditions, state.valid_aliases)
        return state
    target, value = stmt.target.root, stmt.value
    written = stmt.target
    present, conditions = state.present, state.conditions.copy()
    valid = state.valid_aliases
    if resets_root_selection(stmt, None if slots is None else slots[target]):
        # A cursor's availability is decided by its test, not by its write.
        known = (None if isinstance(value, (MIRIteratorInit, MIRIteratorAdvance)) else
                 written_selection(stmt if isinstance(stmt, MIRStorageInit) else value, incoming))
        # The write replaces every selection made at or under the written place.
        present = frozenset(f for f in present if not f[0].lies_under(written))
        valid -= (aliases or {}).get(written, frozenset())
        conditions = {}
        for slot, outcomes in state.conditions.items():
            kept = tuple(None if facts is None else frozenset(f for f in facts if not f[0].lies_under(written))
                         for facts in outcomes)
            _remember(conditions, slot, (kept[0], kept[1]), present)
        if known is not None:
            present |= {(written, known)}
    elif target in booleans:
        match value:
            case MIRIsAlternative() if not fields and value.source.projections:
                outcomes = (present, present)
            case MIRIsAlternative() | MIRIteratorHasNext():
                tested = MIRPlace(value.source) if isinstance(value, MIRIteratorHasNext) else value.source
                domain = (domains or {}).get(tested)
                if domain is None:
                    # A tested field: its sum's alternatives; a cursor has one or none.
                    count = (len(place_shape(tested, slots, layouts).alternatives)
                             if isinstance(value, MIRIsAlternative) and slots is not None else 2)
                    domain = frozenset(range(count))
                selected = (frozenset({1}) if isinstance(value, MIRIteratorHasNext)
                            else frozenset(value.alternatives))
                outcomes = tuple(_combine(present, frozenset({(tested, members)}))
                                 if members else None for members in (domain - selected, selected))
            case MIRRead() if not value.source.projections and value.source.root in booleans:
                outcomes = tuple(_outcome(state, value.source.root, truth) for truth in (False, True))
            case MIRNot():
                outcomes = tuple(_outcome(state, value.operand, not truth) for truth in (False, True))
            case MIRConstant():
                outcomes = tuple(present if value.value is truth else None for truth in (False, True))
            case _:
                outcomes = (present, present)
        _remember(conditions, target, (outcomes[0], outcomes[1]), present)
    if isinstance(value, MIRUnionExtract) and target in (aliases or {}).get(_wrapper(value.source), frozenset()):
        valid |= {target}
    return _State(present, conditions, valid)


def _missing(place: MIRPlace, state: _State, alias_slots: set[MIRSlotId], point: MIRPoint,
             fields: bool = True) -> list[MIRPresenceIssue]:
    issues = []
    if place.root in alias_slots and place.root not in state.valid_aliases:
        issues.append(MIRPresenceIssue(point, MIRPresenceIssueKind.FRESHNESS,
                                       "union payload alias used after holder replacement or storage end"))
    facts = dict(state.present)
    for depth, projection in enumerate(place.projections):
        wrapper = MIRPlace(place.root, place.projections[:depth])
        if not fields and wrapper.projections:
            continue
        if isinstance(projection, MIRUnionPayload) and facts.get(wrapper) != frozenset({projection.alternative}):
            issues.append(MIRPresenceIssue(point, MIRPresenceIssueKind.SELECTION,
                                           "payload access without current presence proof"))
    return issues


def _analyze_presence(fn: MIRFunction, resolve: Resolve | None, regions: MIRRegionFlow) -> MIRPresence:
    """Solve selection/freshness after structural and definite-assignment
    checks. Without `resolve` no selection on a projected place is recorded
    or demanded: the facts the first dependency run reads, before referents
    exist (`prepare.prepare`). With it, field selections are recorded and
    demanded, each ending where `_kill_field_facts` says over the referents
    `resolve` gives."""
    blocks = {b.id: b for b in fn.blocks}
    edge_facts: dict[MIREdge, Facts] = {}
    booleans = {s.id for s in fn.slots if s.type == BOOL and s.shape.is_scalar}
    slots = {s.id: s for s in fn.slots}
    domains: dict[MIRPlace, frozenset[int]] = {}
    for s in fn.slots:
        if s.shape.cls in (MIRClass.OPTIONAL, MIRClass.UNION) or s.shape.holding is MIRHolding.CURSOR:
            domains[MIRPlace(s.id)] = (frozenset(range(len(s.shape.alternatives)))
                                       if s.shape.holding is not MIRHolding.CURSOR else frozenset({0, 1}))
    layouts = fn.record_layouts
    fields = resolve is not None

    def kill_at(point: MIRPoint) -> Kill | None:
        if resolve is None:
            return None
        return lambda state, stmt: _kill_field_facts(state, stmt, point, slots, layouts, resolve)
    alias_slots = {s.id for s in fn.slots if s.shape.holding is MIRHolding.ALIAS}
    aliases_by_wrapper: dict[MIRPlace, set[MIRSlotId]] = {}
    for slot in fn.slots:
        if slot.alias_source is not None:
            aliases_by_wrapper.setdefault(_wrapper(slot.alias_source), set()).add(slot.id)
    aliases = {wrapper: frozenset(ids) for wrapper, ids in aliases_by_wrapper.items()}
    incoming: dict[MIRBlockId, _State] = {}
    edges: dict[tuple[MIRBlockId, MIRBlockId, bool | None], _State] = {}
    predecessors: dict[MIRBlockId, set[tuple[MIRBlockId, MIRBlockId, bool | None]]] = {
        bid: set() for bid in blocks
    }
    work = BlockWorklist(dataflow_order(fn), (fn.entry,))
    while work:
        bid = work.pop()
        sources = [edges[e] for e in predecessors[bid] if e in edges]
        if bid == fn.entry:
            sources.append(_State())
        if not sources:
            continue
        state = _join(sources)
        incoming[bid] = state
        for index, stmt in enumerate(blocks[bid].statements):
            state = _transfer(state, stmt, booleans, domains, aliases, slots, layouts,
                              kill_at(MIRPoint(bid, index)), fields)
        term = blocks[bid].terminator
        outgoing: list[tuple[MIRBlockId, bool | None, _State | None]] = []
        match term:
            case MIRReturn():
                edge_facts[MIREdge(bid)] = state.present
            case MIRGoto():
                outgoing.append((term.target, None, state))
            case MIRBranch():
                for target, truth in ((term.then, True), (term.otherwise, False)):
                    facts = _outcome(state, term.condition, truth)
                    branch = None
                    if facts is not None:
                        conditions = state.conditions.copy()
                        _remember(conditions, term.condition,
                                  (None, facts) if truth else (facts, None), facts)
                        branch = _State(facts, conditions, state.valid_aliases)
                    outgoing.append((target, truth, branch))
        for target, truth, branch in outgoing:
            edge = MIREdge(bid, int(truth is False))
            if branch is None:
                edge_facts.pop(edge, None)
            else:
                edge_facts[edge] = branch.present
                transition = regions.edges[edge]
                forgotten = transition.reset | transition.ended
                if forgotten:
                    present = frozenset(f for f in branch.present if f[0].root not in forgotten)
                    conditions: dict[MIRSlotId, Outcomes] = {}
                    for slot, outcomes in branch.conditions.items():
                        if slot not in forgotten:
                            kept = tuple(None if facts is None
                                         else frozenset(f for f in facts if f[0].root not in forgotten)
                                         for facts in outcomes)
                            _remember(conditions, slot, (kept[0], kept[1]), present)
                    stale = frozenset().union(*(ids for wrapper, ids in aliases.items() if wrapper.root in forgotten))
                    branch = _State(present, conditions, branch.valid_aliases - stale - forgotten)
            key = (bid, target, truth)
            predecessors[target].add(key)
            if edges.get(key) != branch:
                if branch is None:
                    edges.pop(key, None)
                else:
                    edges[key] = branch
                work.push(target)
    points: dict[MIRPoint, Facts] = {}
    issues: list[MIRPresenceIssue] = []
    calls: dict[MIRPoint, MIRPresentCall] = {}
    # Block order, not visit order, so the first issue does not depend on scheduling.
    for bid in (block.id for block in fn.blocks if block.id in incoming):
        state = incoming[bid]
        for index, stmt in enumerate(blocks[bid].statements):
            point = MIRPoint(bid, index)
            points[point] = state.present
            if (call := statement_call(stmt)) is not None:
                calls[point] = present_call(call, state.present, slots, initialized_places(stmt, layouts))
            if (isinstance(stmt, MIRAssign) and isinstance(stmt.value, (MIRIteratorRead, MIRIteratorAdvance))
                    and dict(state.present).get(MIRPlace(stmt.value.source)) != frozenset({1})):
                issues.append(MIRPresenceIssue(point, MIRPresenceIssueKind.SELECTION,
                                               "iterator operation without current availability proof"))
            target = statement_target(stmt)
            places = [target] if target is not None and target.projections else []
            if isinstance(stmt, MIRAssign) and isinstance(stmt.value, (MIRRead, MIRUnionExtract, MIRBorrow, MIRCopy)):
                places.append(stmt.value.source)
            for place in places:
                issues.extend(_missing(place, state, alias_slots, point, fields))
            state = _transfer(state, stmt, booleans, domains, aliases, slots, layouts, kill_at(point), fields)
        points[MIRPoint(bid, len(blocks[bid].statements))] = state.present
    return MIRPresence(fn, MappingProxyType(points), MappingProxyType(domains), tuple(issues),
                       MappingProxyType(edge_facts),
                       MappingProxyType(calls))
