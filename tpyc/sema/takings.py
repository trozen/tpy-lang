"""What each place that takes ownership does with the parts it is given:
`take` writes one `Taking` per place, keyed by the boundary receiving the
value, while the walk stands at it; the body's settlement answers each part
once (`answer_parts`), a closure's captures excepted, which `capture_copies`
answers (`take_capture`); `publish_takings` publishes them as
`TpyModule.takings`.
"""

from __future__ import annotations

from collections import Counter
from enum import Enum
from typing import TYPE_CHECKING, Mapping, NamedTuple

from ..facts import provides
from ..identity_map import IdentityMap, IdentitySet
from ..modules.type_resolution import (get_iterable_element_type,
                                       owning_element_slot)
from ..parse import (TpyAssign, TpyExpr, TpyListRepeat, TpyModule, TpyName,
                     TpyNamedExpr, TpyTupleLiteral, TpyVarDecl)
from ..parse.nodes import as_name_read
from ..type_def_registry import is_array, is_dict, is_list, is_set
from ..typesys import (AnyType, ListRepeatType, NominalType, OwnType, TpyType,
                       contains_pending_leaf, contains_reference_type,
                       is_protocol_type, unwrap_optional_own, unwrap_own,
                       unwrap_qualifiers, unwrap_readonly, unwrap_ref_type)
from ..value_category import (bare_tuple, peel_coerce, peel_value_wrappers,
                              select_arms)
from .landings import Boundary, Role
from .literal_utils import constant_value
from .pending_num import at_path
from .source_records import Leaf, LeafPermission, SinkRead, read_record

if TYPE_CHECKING:
    from ..parse import TpyLambda, TpyNestedDef
    from .compatibility import TypeCompatibility
    from .context import SemanticContext
    from .elem_paths import ElemPath


class Answer(Enum):
    NEW = "new"
    MOVED = "moved"
    COPIED = "copied"
    SHARED = "shared"


class PartAnswer(NamedTuple):
    answer: Answer
    # An open payload: a copy only where the instantiation's type has one to
    # make.
    hedged: bool = False
    # The program spells the copy (`copy()`).
    explicit: bool = False
    # False: a copy no diagnostic speaks for.
    declared: bool = True


Answers = tuple[tuple['ElemPath', PartAnswer], ...]


class Taking(NamedTuple):
    """One place's entry; immutable, replaced whole."""
    # As written: a walrus stays one, whose value a reader peels. None at a
    # closure's capture, which reads a variable no expression names, and at a
    # spread argument, whose elements none does.
    source: TpyExpr | None
    slot: TpyType
    # The parts of the source something the liveness marks cannot see still
    # points into: asked at the line, since the borrow state at settlement
    # is that of the end of the body.
    borrowed: 'frozenset[ElemPath]'
    # The source is an iterator whose elements the slot takes over, and it
    # only lends them: its own move gives none away.
    elements_lent: bool = False
    # The objects the place needs of its own for the one it is given: the
    # count of a list repeat, None where it is not known.
    fills: int | None = 1
    # The chained store the place is a target of (`TpyVarDecl.chain`).
    chain: int | None = None
    # Per part the slot could own; None until the body settles.
    answers: Answers | None = None
    # More than one place keeps the value as its own: this one needs several
    # objects, or it shares the value with the other targets of its chain.
    # Known with the answers.
    several: bool = False

    def __deepcopy__(self, _memo: dict) -> 'Taking':
        return self


# holder -> {role: entry}
TakingTable = IdentityMap


def take(compat: 'TypeCompatibility', boundary: Boundary | None,
         source: TpyExpr | None, slot: TpyType | None, *,
         registered: bool = False, stands: bool = True,
         elements_lent: bool = False) -> None:
    """The place at `boundary` receives `source` into `slot`. Writes nothing
    where the slot owns no part (asked here, but of a sink's own
    registration, `registered`), or where the slot step does not commit.
    `stands` False: a registration another one of the same source stands
    over, which writes only a place that has no entry. `elements_lent`:
    `Taking.elements_lent`, which a place that has its entry learns last."""
    ctx = compat.ctx
    note_asked(ctx, boundary, source)
    if source is None or slot is None or not ctx.slot_step_commits():
        return
    if not registered and not compat.slot_owns_part(
            unwrap_optional_own(slot) or slot):
        return
    if boundary is None:
        return
    fs = ctx.func
    table = ctx.module_takings if fs.settled else fs.body_takings
    placed = table.get(boundary.holder, {}).get(boundary.role)
    if placed is not None and elements_lent:
        source, slot = placed.source, placed.slot
    elif placed is not None and not stands:
        return
    if (placed is not None and registered
            and peel_value_wrappers(placed.source)
            is peel_value_wrappers(source)):
        # A sink registers the part of the slot that owns (the payload of
        # `Own[P] | None`), and a walrus as the read of its name; the place
        # keeps what it declares and is given.
        source, slot = placed.source, placed.slot
    reg = None if registered else fs.tuple_sinks.get(
        peel_value_wrappers(source))
    if reg is not None and isinstance(reg.binds, TpyNamedExpr):
        compat.drop_binding_words(reg)
    entry = Taking(source, slot, _borrowed_parts(compat, source),
                   elements_lent, _fills(ctx, boundary.holder),
                   _chain(ctx, boundary.holder, source))
    if fs.settled or fs.copies_from is None:
        # No walk holds the state's copies: a check run after the body
        # settled, a default's analysis. The place answers at once.
        entry = _answered(compat, boundary, entry, recorded=registered)
        _index(ctx, boundary, entry)
    _put(table, boundary, entry)


def capture_boundary(closure: 'TpyLambda | TpyNestedDef',
                     name: str) -> Boundary:
    """The place `closure` holds its capture `name` in."""
    return Boundary(closure, ("capture", name))


def take_capture(ctx: 'SemanticContext', closure: 'TpyLambda | TpyNestedDef',
                 name: str, slot: TpyType, answers: Answers) -> None:
    """`closure` captures the variable `name` of type `slot`, with
    `answers`: how a closure holds what it captures is decided for all of
    them at once (`capture_copies`), not at the body's settlement."""
    _take_answered(ctx, capture_boundary(closure, name), slot, answers)


def take_spread(compat: 'TypeCompatibility', boundary: Boundary,
                slot: TpyType) -> None:
    """A `*xs` argument at a `*args` parameter of element type `slot`: the
    callee reads the elements where the container holds them, so an owning
    slot shares each part it would own."""
    parts = compat.slot_owned_parts(slot)
    if parts and compat.ctx.slot_step_commits():
        _take_answered(compat.ctx, boundary, slot, tuple(
            (path, PartAnswer(Answer.SHARED)) for path in sorted(parts)))


def _take_answered(ctx: 'SemanticContext', boundary: Boundary, slot: TpyType,
                   answers: Answers) -> None:
    """The place at `boundary` takes what no expression names one by one,
    with `answers` decided."""
    entry = Taking(None, slot, frozenset(), answers=answers)
    if ctx.func.settled:
        _publish(ctx, boundary, entry)
    else:
        _put(ctx.func.body_takings, boundary, entry)


def capture_taking(ctx: 'SemanticContext',
                   closure: 'TpyLambda | TpyNestedDef', name: str) -> Taking:
    """The entry `take_capture` wrote for `name`."""
    table = ctx.module_takings if ctx.func.settled else ctx.func.body_takings
    at = capture_boundary(closure, name)
    return table[at.holder][at.role]


def _fills(ctx: 'SemanticContext', holder: object) -> int | None:
    """`Taking.fills` of a place `holder` holds."""
    if not isinstance(holder, TpyListRepeat):
        return 1
    count, _read = constant_value(holder.count, ctx.get_expr_type,
                                  ctx.constant_ref_value)
    return count if isinstance(count, int) else None


def _chain(ctx: 'SemanticContext', holder: object,
           source: TpyExpr) -> int | None:
    """`Taking.chain` of a place `holder` holds: the chain of the statement
    under analysis, where what it stores is `source` -- a setter's call holds
    the argument, not the statement -- but for a walrus the value passes on
    its way, which is no target."""
    stmt = ctx.func.borrow_tracker.current_stmt
    stored = (stmt.init if isinstance(stmt, TpyVarDecl)
              else stmt.value if isinstance(stmt, TpyAssign) else None)
    if (stored is None or stmt.chain is None
            or isinstance(holder, TpyNamedExpr)
            or peel_value_wrappers(stored) is not peel_value_wrappers(source)):
        return None
    return stmt.chain


def _borrowed_parts(compat: 'TypeCompatibility', source: TpyExpr,
                    path: 'ElemPath' = (), bound: frozenset[str] = frozenset()
                    ) -> 'frozenset[ElemPath]':
    """`Taking.borrowed` of `source` at `path`: a name is asked as itself, a
    literal per member, and a walrus as the value under it too. The names
    `bound` by walruses on the way are no borrowers of that value: whether
    they are read again is the walrus's own question (`_handed_on`)."""
    read = peel_coerce(source)
    if isinstance(read, TpyNamedExpr):
        under = _borrowed_parts(compat, read.value, path,
                                bound | {read.target})
        # What borrowed a rebound name before points into its old object.
        name = as_name_read(read)
        return (under | {path} if name is not read
                and compat.borrowed_in_statement(name) else under)
    if isinstance(read, TpyTupleLiteral):
        return frozenset().union(*(
            _borrowed_parts(compat, m, path + (i,), bound)
            for i, m in enumerate(read.elements)))
    return (frozenset({path}) if isinstance(read, TpyName)
            and (compat.has_hidden_borrower(read, but=bound)
                 or compat.borrowed_in_statement(read)) else frozenset())


# The type argument of the container a literal's or comprehension's
# expression field fills.
_ELEMENT_ARG = {"elements": 0, "element_expr": 0, "keys": 0, "key_expr": 0,
                "values": 1, "value_expr": 1}


def element_slot(built: TpyType | None, role: Role) -> TpyType | None:
    """The element slot the place at `role` of a literal or comprehension
    building `built` fills; None for any other place."""
    k = _ELEMENT_ARG.get(role[0])
    if k is None or built is None:
        return None
    built = unwrap_qualifiers(built)
    if is_array(built):
        return OwnType(built.type_args[0])
    if not (is_list(built) or is_dict(built) or is_set(built)):
        return None
    return OwnType(built.type_args[k])


def note_asked(ctx: 'SemanticContext', boundary: Boundary | None,
               source: TpyExpr | None) -> None:
    """Under the test harness: the place at `boundary` was asked what it
    does with `source`, whatever the answer (`taking_presence`)."""
    if (ctx.asked_takings is not None and boundary is not None
            and source is not None):
        _put(ctx.asked_takings, boundary, source)


def _put(table: TakingTable, boundary: Boundary, value: object) -> None:
    entry = table.get(boundary.holder)
    if entry is None:
        entry = {}
        table[boundary.holder] = entry
    entry[boundary.role] = value


def forget_takings(ctx: 'SemanticContext', holder: object) -> None:
    """Drop what `holder`, a node another replaced, was noted to take."""
    for table in (ctx.func.body_takings, ctx.asked_takings):
        if table is not None and holder in table:
            del table[holder]


def _publish(ctx: 'SemanticContext', boundary: Boundary,
             entry: Taking) -> None:
    """Answered `entry` into the module's table; a slot still open there is
    settled with the enclosing body."""
    _put(ctx.module_takings, boundary, entry)
    if contains_pending_leaf(entry.slot):
        ctx.open_taking_slots.append(boundary)


def _index(ctx: 'SemanticContext', boundary: Boundary,
           entry: Taking) -> None:
    """Answered `entry`'s place speaks for its source; of two places taking
    one, a walrus and the sink around it, the sink's."""
    if entry.source is None:
        return
    key = peel_value_wrappers(entry.source)
    if (not isinstance(boundary.holder, TpyNamedExpr)
            or key not in ctx.taken_at):
        ctx.taken_at[key] = boundary


class _Taken(NamedTuple):
    """What took a source: its answers, `path` of the source among their
    paths, and whether several places keep the value (`Taking.several`)."""
    answers: Answers
    path: 'ElemPath'
    several: bool


def _taken_of(ctx: 'SemanticContext', key: TpyExpr,
              path: 'ElemPath') -> _Taken | None:
    """What took peeled source `key`: its place, or, where a sink registered
    it at no place of its own (an arm of a select, whose place takes the
    select, an open list checked at the slot of its elements), its record.
    None where nothing took it."""
    at = ctx.taken_at.get(key)
    if at is not None:
        table = (ctx.module_takings if at.holder in ctx.module_takings
                 else ctx.func.body_takings)
        entry = table[at.holder][at.role]
        assert entry.answers is not None, "a copy asked of a place not settled"
        return _Taken(entry.answers, path, entry.several)
    rec = ctx.source_records.get(key)
    return (None if rec is None else _Taken(
        answer_parts(ctx, key, frozenset(), rec.leaves), path, False))


def _member(literal: TpyExpr, path: 'ElemPath') -> TpyExpr | None:
    """The member written at `path` of tuple literal `literal`; None below a
    select of literals, which writes one per arm."""
    for i in path:
        if not isinstance(literal, TpyTupleLiteral):
            return None
        literal = peel_coerce(literal.elements[i])
    return literal


def _taken(ctx: 'SemanticContext', source: TpyExpr | None,
           path: 'ElemPath') -> _Taken | None:
    """What took the part at `path` of `source`: the place that took it, or
    the literal it is a member of. None where no place did."""
    if source is None:
        return None
    key = peel_value_wrappers(source)
    at = ctx.taken_at.get(key)
    if key in ctx.member_sources:
        # The literal around a walrus member answers for the member, as a
        # sink around one does; the binding for the value under the walrus,
        # and a member at a place of its own (`Callable`) for itself.
        literal, prefix = ctx.member_sources[key]
        own = at is not None and (
            isinstance(at.holder, TpyTupleLiteral)
            or isinstance(at.holder, TpyNamedExpr)
            and (member := _member(literal, prefix)) is not None
            and peel_coerce(source) is not member)
        taken = None if own else _taken_of(ctx, literal, prefix + path)
        if taken is not None:
            return taken
    return _taken_of(ctx, key, path)


def copies_at(ctx: 'SemanticContext', source: TpyExpr | None,
              path: 'ElemPath') -> bool | None:
    """THE question a copy diagnostic asks: whether the place that took
    `source` -- itself, or the literal it is a member of -- makes a declared
    copy of a part at or under `path`. None where no place took it."""
    taken = _taken(ctx, source, path)
    if taken is None:
        return None
    return any(part.answer is Answer.COPIED and part.declared
               for p, part in taken.answers
               if p[:len(taken.path)] == taken.path)


def kept_by_several(ctx: 'SemanticContext', source: TpyExpr | None,
                    path: 'ElemPath') -> bool:
    """Whether several places keep the part at `path` of `source` as their
    own (`Taking.several`)."""
    taken = _taken(ctx, source, path)
    return taken is not None and taken.several


def settle_takings(compat: 'TypeCompatibility', regs: IdentityMap) -> None:
    """Answer every entry of the settled body, whose sinks registered
    `regs`, and move them into the module's table."""
    ctx = compat.ctx
    body, ctx.func.body_takings = ctx.func.body_takings, IdentityMap()
    if ctx.asked_takings is not None:
        _assert_registrations_taken(ctx, body, regs)
    kept: Counter[int] = Counter()
    for holder, roles in body.items():
        for role, entry in roles.items():
            boundary = Boundary(holder, role)
            if entry.source is None:
                # Answered where it was taken (`_take_answered`).
                _publish(ctx, boundary, entry)
                continue
            key = peel_value_wrappers(entry.source)
            reg = regs.get(key)
            # A walrus's value has one record, of its binding or of the sink
            # around it -- a tuple member's, of the tuple's copy; the other
            # place is judged at its own slot, as a member the record of its
            # literal has no part for is.
            binding = reg.binds if reg is not None else None
            recorded = (binding is holder and key not in ctx.member_sources
                        if isinstance(holder, TpyNamedExpr)
                        else not isinstance(binding, TpyNamedExpr)
                        and not isinstance(holder, TpyTupleLiteral))
            entry = _answered(compat, boundary, entry, recorded=recorded)
            if entry.chain is not None and any(
                    part.answer is not Answer.SHARED
                    for _path, part in entry.answers):
                kept[entry.chain] += 1
            _publish(ctx, boundary, entry)
            _index(ctx, boundary, entry)
    for holder, roles in body.items():
        for role, entry in roles.items():
            if kept[entry.chain] > 1:
                placed = ctx.module_takings[holder]
                placed[role] = placed[role]._replace(several=True)


def _assert_registrations_taken(ctx: 'SemanticContext', body: TakingTable,
                                regs: IdentityMap) -> None:
    """Every sink's registration has its taking, but for a literal's member,
    which the literal's own answers, an operand of a select, which the
    select's does, and an open list registered for the slot of its elements,
    which are places of their own."""
    taken = IdentitySet()
    for roles in body.values():
        for entry in roles.values():
            if entry.source is None:
                continue
            read = peel_value_wrappers(entry.source)
            taken.update(peel_value_wrappers(x) for x in
                         (read, *(select_arms(read, leaves=True) or ())))
    for key, reg in regs.items():
        assert (key in taken or key in ctx.taken_at
                or key in ctx.member_sources
                or (is_list(unwrap_own(ctx.get_expr_type(key)))
                    and not is_list(unwrap_own(reg.slot)))), (
            "an owning sink registered a source at no boundary",
            reg.sink, reg.slot, key, key.loc)


def container_elements(slot: TpyType) -> list[TpyType]:
    """The elements container slot `slot` takes over from an argument it is
    lent (`dict[Own[K], Own[V]]`): its `Own` type arguments. None for a slot
    that takes the argument itself (`Own[list[Own[T]]]`)."""
    slot = unwrap_readonly(unwrap_ref_type(slot))
    if is_protocol_type(slot) or not isinstance(slot, NominalType):
        return []
    return [t.wrapped for t in slot.inner_types() if isinstance(t, OwnType)]


def taken_elements(ctx: 'SemanticContext', slot: TpyType) -> list[TpyType]:
    """THE elements owning slot `slot` takes over from what it is given: the
    step of an iterating protocol, also under the `Own` a registration adds,
    or those of a container (`container_elements`). None where the slot
    takes the object itself."""
    if owning_element_slot(unwrap_own(slot), ctx.registry):
        return [get_iterable_element_type(unwrap_own(slot), ctx.registry)]
    return container_elements(slot)


def takes_values_alone(ctx: 'SemanticContext', slot: TpyType) -> bool:
    """Whether `slot` takes over elements alone, and they are values, copied
    unseen: it owns no object of what it is given."""
    taken = taken_elements(ctx, slot)
    return bool(taken) and not any(map(contains_reference_type, taken))


def _answered(compat: 'TypeCompatibility', boundary: Boundary, entry: Taking,
              *, recorded: bool) -> Taking:
    """`entry` with its answers: from the record of its source where that
    record was built for it (`recorded`), else from the leaves the same
    builder gives the source at the entry's slot."""
    if takes_values_alone(compat.ctx, entry.slot):
        # The leaf cannot say so: the lowering moves the container by it.
        return entry._replace(answers=())
    source = as_name_read(entry.source)
    rec = read_record(compat.ctx, source) if recorded else None
    # The record of an iterator speaks for the object the lowering moves.
    if rec is not None and not entry.elements_lent:
        leaves = rec.leaves
    else:
        leaves = _own_leaves(compat, boundary, source, entry)
    answers = _handed_on(
        compat, entry, answer_parts(compat.ctx, source, entry.borrowed,
                                    leaves, lowered=rec is not None))
    fills = entry.fills
    if isinstance(boundary.holder, TpyListRepeat) and _stays_lazy(
            compat.ctx, boundary.holder):
        # Kept lazy, a repeat holds the one object it hands out each time.
        fills = 1
    several = fills is None or fills > 1
    return entry._replace(
        answers=_repeated(compat, entry.slot, answers) if several else answers,
        fills=fills, several=several)


def _stays_lazy(ctx: 'SemanticContext', repeat: TpyListRepeat) -> bool:
    """Whether `repeat` is never built as a container: the list slot it is
    written at builds one whatever the repeat's own type is."""
    if not isinstance(ctx.get_expr_type(repeat), ListRepeatType):
        return False
    info = ctx.list_literal(ctx.own_literal_id(repeat))
    return info is None or not info.built_at_list_slot


def _repeated(compat: 'TypeCompatibility', slot: TpyType,
              answers: Answers) -> Answers:
    """`answers` of a place that needs several objects of the one it is given
    into `slot`: whatever that one is, every further one is a copy."""
    def copied(path: 'ElemPath', part: PartAnswer) -> PartAnswer:
        if part.answer is Answer.SHARED:
            return part
        permission = compat.copy_permission(at_path(unwrap_own(slot), path))
        return (part if permission is LeafPermission.VALUE else PartAnswer(
            Answer.COPIED, hedged=permission is LeafPermission.HEDGED))
    return tuple((path, copied(path, part)) for path, part in answers)


def _own_leaves(compat: 'TypeCompatibility', boundary: Boundary,
                source: TpyExpr, entry: Taking
                ) -> 'Mapping[ElemPath, Leaf]':
    """The leaves of `source` at the slot of `entry`, which no record
    holds."""
    holder = boundary.holder
    reg = SinkRead(source, entry.slot, compat.sink_at(boundary),
                   binds=holder if isinstance(holder, TpyNamedExpr) else None,
                   elements_lent=entry.elements_lent)
    return compat.sink_leaves(reg, compat.handover_of(reg))


def _handed_on(compat: 'TypeCompatibility', entry: Taking,
               answers: Answers) -> Answers:
    """`answers` with each copy of a part a walrus binds on its way to the
    place (`xs.append(q := p)`) answered as the value under the walrus is at
    the same slot, where nothing else reaches the object afterwards: every
    name so bound is dead, and nothing borrowed the value before. A
    `copy()` under it is the binding's, not the place's. A local bound to
    such a value (`x = (q := p)`) shares the object `q` holds, and owns it
    alone only where `q` is dead."""
    slot = unwrap_optional_own(entry.slot) or entry.slot

    def handed(path: 'ElemPath', part: PartAnswer) -> PartAnswer:
        if part.answer is Answer.SHARED or _covers(entry.borrowed, path):
            return part
        value, below, walruses = under_walruses(entry.source, path)
        if not walruses:
            return part
        if not all(map(compat.walrus_dies, walruses)):
            return (part if compat.slot_owns_part(slot)
                    else PartAnswer(Answer.SHARED))
        if part.answer is not Answer.COPIED:
            return part
        reg = SinkRead(value, OwnType(unwrap_own(
            at_path(unwrap_own(slot), path[:len(path) - len(below)]))))
        if (part.hedged or taken_elements(compat.ctx, entry.slot)
                or any(compat.ctx.is_type_non_copyable(unwrap_own(t)) for t in (
                    at_path(unwrap_own(slot), path),
                    compat.ctx.get_expr_type(value)) if t is not None)):
            # The words of a hedge and of a type without a copy speak for the
            # C++, which copies; the elements are not what the names held.
            return part
        under = answer_parts(compat.ctx, value, frozenset(),
                             compat.sink_leaves(reg, compat.handover_of(reg)))
        return dict(under).get(below, part)._replace(explicit=False)
    return tuple((path, handed(path, part)) for path, part in answers)


def under_walruses(source: TpyExpr, path: 'ElemPath' = ()
                   ) -> 'tuple[TpyExpr, ElemPath, list[TpyNamedExpr]]':
    """The value that arrives at element `path` of `source`, the rest of
    `path` below it, and the walruses it passes."""
    walruses: list[TpyNamedExpr] = []
    while True:
        source = peel_coerce(source)
        if isinstance(source, TpyNamedExpr):
            walruses.append(source)
            source = source.value
        elif isinstance(source, TpyTupleLiteral) and path:
            source, path = source.elements[path[0]], path[1:]
        else:
            return source, path, walruses


def _covers(parts: 'frozenset[ElemPath]', path: 'ElemPath') -> bool:
    """Whether `parts` holds `path` or a whole it is part of."""
    return any(path[:n] in parts for n in range(len(path) + 1))


def answer_parts(ctx: 'SemanticContext', source: TpyExpr,
                 borrowed: 'frozenset[ElemPath]',
                 leaves: 'Mapping[ElemPath, Leaf]', *,
                 lowered: bool = True) -> Answers:
    """THE answer of each part of `source`, `borrowed` at those parts, from
    the leaves it has at its slot. A part holding no object (`None`, a
    number) has none, nor one whose copy a `ValueType` bound makes
    unobservable. `lowered`: the C++ moves by these leaves, so a move of a
    borrowed part is its defect, which no words can declare a copy."""
    return tuple(
        (path, _part(leaf, _covers(borrowed, path), lowered))
        for path, leaf in leaves.items()
        if leaf.permission is not LeafPermission.VALUE
        and _holds_object(ctx, source, path))


def _part(leaf: Leaf, borrowed: bool, lowered: bool) -> PartAnswer:
    if not leaf.slot_owns or leaf.permission is LeafPermission.PASS:
        return PartAnswer(Answer.SHARED)
    match leaf.permission:
        case LeafPermission.MOVE:
            if not leaf.borrowed:
                return PartAnswer(Answer.NEW)
            if borrowed:
                return PartAnswer(Answer.COPIED, declared=not lowered)
            return PartAnswer(Answer.MOVED)
        case LeafPermission.WARNED:
            return PartAnswer(Answer.COPIED)
        case LeafPermission.HEDGED:
            return PartAnswer(Answer.COPIED, hedged=True)
        case LeafPermission.EXPLICIT:
            return PartAnswer(Answer.NEW, explicit=True)
    assert leaf.permission is LeafPermission.UNDECLARED, leaf
    return PartAnswer(Answer.COPIED, declared=False)


def _holds_object(ctx: 'SemanticContext', source: TpyExpr,
                  path: 'ElemPath') -> bool:
    """Whether the value at `path` of `source` is one two holders could
    share: a member a literal spells is judged by its own type, under the
    coercion into its slot, any other by its element of the source's."""
    # An `Any` holds the object the slot reads out of it.
    node = peel_value_wrappers(source)
    while path and isinstance(node, TpyTupleLiteral):
        node, path = peel_value_wrappers(node.elements[path[0]]), path[1:]
    t = ctx.get_expr_type(node)
    for i in path:
        whole = bare_tuple(t)
        if whole is None:
            return True
        t = whole.element_types[i]
    return (t is None or isinstance(t, AnyType)
            or contains_reference_type(t))


def merge(ctx: 'SemanticContext', held: TakingTable) -> None:
    """The answered entries of `held` into the module's table."""
    for holder, roles in held.items():
        for role, entry in roles.items():
            boundary = Boundary(holder, role)
            _put(ctx.module_takings, boundary, entry)
            _index(ctx, boundary, entry)


@provides(TpyModule.takings)
def publish_takings(ctx: 'SemanticContext', module: TpyModule) -> None:
    TpyModule.takings.publish(module, ctx.module_takings)
