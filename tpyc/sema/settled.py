"""Each number literal's settled type, recorded where sema decides its slot.

A literal-valued node enters a slot at a boundary: its record is
`Settled(source, slot, row, kind)` under `Boundary(holder, role)` and an
element path. The writers are the deciders themselves: the check's carrier
(`note_literal`, `note_elements`, `register_settled`, `note_into_any`) and,
where no check runs, the decider of each position (operators, comparisons,
selects, stores into pending containers, no-slot positions). Every write goes
through `write`, on the lifecycle of the node types (`write`).

Tables: `FunctionTrackingState.body_settled` (rolled back with a trial)
moves into `SemanticContext.module_settled` when the body settles; the
pending leaves of its slots are resolved first (`settle_slots`), and the
body's reads typed by a literal or a pending type get their settled type
(`record_reads`), kept in the same tables under the read's own boundary.
A trial and a default's analysis keep the module table of their own.
`publish_settled_types` publishes the module's records as
`TpyModule.settled_types`, every slot resolved to the literal's final type
(`literal_at`); `final_type`, `settled_at`, `operand_types` and
`folded_into` read them, and `expr_type` reads any expression.
"""

from __future__ import annotations

import dataclasses
from enum import Enum
from typing import TYPE_CHECKING, Any, Callable, NamedTuple

from ..coercions import any_stored_type, int_literal_fits_fixed_int
from ..facts import provides
from ..identity_map import IdentityMap, IdentitySet
from ..parse import TpyModule
from ..parse.nodes import (TpyAssign, TpyBinOp, TpyCoerce,
                           TpyDictComprehension, TpyExpr, TpyFloatLiteral,
                           TpyFString, TpyIfExpr, TpyIntLiteral,
                           TpyListComprehension, TpyListRepeat,
                           TpySetComprehension, TpySlice, TpySubscript,
                           SubscriptDunder, TpyTupleLiteral, TpyUnaryOp,
                           field_nodes, is_parse_node, past_cast)
from ..prescan import literal_constant
from ..type_def_registry import is_big_int_type, is_fixed_int_type
from ..typesys import (FLOAT, AliasRef, AnyType, CompareHow, FloatLiteralType,
                       IntLiteralType, ListRepeatType, LiteralType,
                       OptionalType, PendingNumType, PendingViewType,
                       SlotKind, RecursiveAliasInstanceType, TpyType,
                       TupleType, TypeParamRef, UnionType,
                       contains_pending_leaf, contains_type_param,
                       is_any_float_type, nests_pending_view, peel_slot,
                       resolve_int_literals,
                       unwrap_final, unwrap_own)
from .element_slots import ELEMENT_ARG, element_slot
from .landings import (Boundary, Role, boundary_of, param_boundary,
                       subscript_boundary, union_members)

if TYPE_CHECKING:
    from .context import SemanticContext

# The slot of a literal entering a union element slot no check decided (a
# repeat's element at `list[int8 | int64]`): no settled type.
UNDECIDED = "undecided"
COMPARE_OPS = frozenset({"==", "!=", "<", "<=", ">", ">="})
# The role a read's settled type is kept under, at the read itself.
READ = ("read", None)

Path = tuple


class Kind(Enum):
    """Who wrote a record, which decides what a later write may replace."""
    # The check that received the value (its carrier, a constructor's picked
    # parameter, a default's landing): a gap write yields to it
    # (`check_stands`).
    CHECK = "check"
    # A container's elements at its resolved type (a join, a resolution):
    # under the check's own element record by design.
    RESOLUTION = "resolution"
    # A position with no slot: yields to any slot record of the same source.
    NO_SLOT = "no slot"
    # Any other decider (an operator, a binding, a select, a store).
    GAP = "gap"
    # The settled type of an expression typed by a literal or a pending type.
    READ = "read"


class Settled(NamedTuple):
    """One literal's entry into one slot. `slot` may be `UNDECIDED`; `via` is
    the union slot a carrier note was landed from (its member is `slot`);
    `row` names the writer (the mutation check keys on it; the codes are
    listed below), `kind` what it is. `cast`: the type of the outermost
    `cast` the literal is under. `committed`: written at a step that commits
    (`write` sets it)."""
    source: Any
    slot: Any
    row: str
    kind: Kind
    via: Any = None
    cast: 'TpyType | None' = None
    committed: bool = False

    def __deepcopy__(self, _memo: dict) -> 'Settled':
        return self


# The row codes, by who decides the slot.
#   The check at the slot (`Kind.CHECK`):
#     A         a value or argument it accepts
#     A-tuple   a tuple literal's leaf at the accepted tuple's element type
#     3a        the elements of a container literal it accepts whole
#     A'-same   an argument typed as its parameter already (a cast)
#     A'-ctor   a builtin constructor's picked variant
#     A'-enum   the value an enum is looked up by, at its own type
#     A'-any    the argument of a written `Any(...)`
#     C-any     the elements of a container boxed into Any
#     A-def-T   a generic default at the slot's declared type
#   A container's own resolution (`Kind.RESOLUTION`):
#     B         a dict or set literal
#     C         a list literal; a comprehension or lazy repeat at no slot
#   A place no check receives (`Kind.GAP`):
#     D         a rebind; the binding a pending number's cells decided
#     D-walrus  a walrus's new name
#     D'        an argument at a pending container's part
#     D'-ins    a store that gives a pending container its part's type
#     E         a new unannotated name
#     F         a binary operator's operand; F-unary: a unary one's
#     G         an augmented assignment's value
#     H:<how>   a comparison or membership operand, by `CompareHow`
#     L         an `and` / `or` operand at the joined type
#     L-equal   the same, or a ternary's arm, typed as the join already
#     N-index, N-obj          a tuple's index; the tuple literal indexed
#     N-slice, N-count        a slice bound; a repeat's count
#   No slot, the literal's own type (`Kind.NO_SLOT`):
#     P-print, P-fstr, P-stmt a print argument, an f-string part, an
#                             expression statement
#     P-test, P-not           a truth test; the operand of `not`
#     P-isinstance            an `isinstance` subject


_LIT = (IntLiteralType, FloatLiteralType)


def peel(t: TpyType) -> TpyType:
    """The payload a slot of type `t` holds, `Final` peeled too."""
    while (u := unwrap_final(peel_slot(t))) is not t:
        t = u
    return t


def peel_source(e: Any) -> Any:
    """The node whose value enters: through coercions and the casts that
    hand back their argument, and through a call a macro replaced (its
    expansion is the value) -- but not into a value boxed into Any
    (`Any(5)`), which enters as the box: its literals are the box's."""
    while True:
        if isinstance(e, TpyCoerce):
            if e.coercion.name == "into_any":
                return e
            e = e.expr
        elif (under := past_cast(e)) is not e:
            e = under
        elif getattr(e, "macro_expansion", None) is not None:
            e = e.macro_expansion
        else:
            return e


def cast_of(e: Any) -> TpyType | None:
    """The type of the outermost cast that hands `e`'s value back."""
    while isinstance(e, TpyCoerce) and e.coercion.name != "into_any":
        e = e.expr
    return e.cast_target_type if past_cast(e) is not e else None


def _is_cast_literal(e: Any) -> bool:
    """A cast over a number token or a fold, whose type is the cast's."""
    src = peel_source(e)
    return cast_of(e) is not None and (
        isinstance(src, (TpyIntLiteral, TpyFloatLiteral)) or is_fold(src))


def _holds_cast_literal(e: Any) -> bool:
    return isinstance(e, TpyTupleLiteral) and any(
        _is_cast_literal(el) or _holds_cast_literal(peel_source(el))
        for el in e.elements)


def is_number_literal_type(t: TpyType | None) -> bool:
    return t is not None and isinstance(peel(t), _LIT)


def literal_valued(ctx: 'SemanticContext', e: Any) -> bool:
    """A number token, or an operator / select analyzed to a number literal
    type."""
    return is_literal_source(peel_source(e), ctx.expr_types.get)


def is_literal_source(e: Any, type_of: Callable[[Any], 'TpyType | None']
                      ) -> bool:
    """`literal_valued` of a source (`peel_source`) `type_of` types."""
    if isinstance(e, (TpyIntLiteral, TpyFloatLiteral)):
        return not isinstance(e.value, bool)
    if isinstance(e, (TpyUnaryOp, TpyBinOp, TpyIfExpr)):
        return is_number_literal_type(type_of(e))
    return False


def is_literal_tuple(ctx: 'SemanticContext', e: Any) -> bool:
    """A tuple literal with a number literal leaf: the slot it enters
    settles it (its own type would say the literal's default width, or the
    type a cast over it names)."""
    t = ctx.expr_types.get(e)
    return isinstance(e, TpyTupleLiteral) and t is not None and (
        _has_literal(t) or _holds_cast_literal(e))


def is_fold(node: Any, known: 'IdentityMap | None' = None) -> bool:
    """`node` is a constant the decider folds from number tokens
    (`prescan.literal_constant`, sema's one folder): an int value, or a
    sign over a float token. Its parts get no record. A cast over a fold
    is not one: the fold under it is the root. `known` holds the answers
    for the operands, and takes this one."""
    while isinstance(node, TpyCoerce):
        node = node.expr
    if not isinstance(node, (TpyUnaryOp, TpyBinOp)):
        return False
    c = literal_constant(node, known)
    if known is not None:
        known[node] = c
    if c is None:
        return False
    if not c.is_float:
        return c.value is not None
    while isinstance(node, TpyUnaryOp) and node.op in ("-", "+"):
        node = node.operand
    return isinstance(node, TpyFloatLiteral)


# ---------------------------------------------------------------- tables

SettledTable = IdentityMap  # holder -> {role: {path: Settled}}


def place_table(ctx: 'SemanticContext') -> SettledTable:
    """The table a write goes to: the body's until it settles (a generator
    expression's stays on its state, handed to the enclosing one)."""
    fs = ctx.func
    if fs is None or (fs.settled and not _is_genexpr(fs)):
        return ctx.module_settled
    return fs.body_settled


def _is_genexpr(fs: Any) -> bool:
    return bool(getattr(fs.current_function, "is_genexpr", False))


def check_stands(ctx: 'SemanticContext', old: 'Settled | None') -> bool:
    """Whether record `old` is a check's that a gap write at this step
    yields to: any check's but one an overload probe wrote, once a step that
    commits decides the slot (the candidate it was written for may have
    lost)."""
    return (old is not None and old.kind is Kind.CHECK
            and (old.committed or not ctx.slot_step_commits()))


def write(ctx: 'SemanticContext', boundary: Boundary, path: Path,
          st: Settled, *, standing: bool, gated: bool = True) -> None:
    """The one write, on the lifecycle of the type sema keeps on the node
    for the lowering (`expr_types`): at every analysis of it, a probe's
    included, the last one standing; never under a query (`gated`); a
    trial drops it with its tables. A standing write replaces the path's
    entry; a gap write replaces any but a check's record that stands
    (`check_stands`)."""
    if gated and ctx.at_query:
        return
    table = place_table(ctx)
    roles = table.get(boundary.holder)
    if roles is None:
        roles = {}
        table[boundary.holder] = roles
    paths = roles.setdefault(boundary.role, {})
    if not standing and check_stands(ctx, paths.get(path)):
        return
    paths[path] = st._replace(committed=ctx.slot_step_commits())


def recorded(ctx: 'SemanticContext', b: Boundary,
             path: Path = ()) -> 'Settled | None':
    return place_table(ctx).get(b.holder, {}).get(b.role, {}).get(path)


def _module_read(ctx: 'SemanticContext', b: Boundary) -> 'Settled | None':
    """`b`'s record in the module's table: a body settled before the one
    settling now (a nested def's)."""
    return ctx.module_settled.get(b.holder, {}).get(b.role, {}).get(())


def move_settled(ctx: 'SemanticContext') -> None:
    """A settled body's records move to the module table. A generator
    expression's stay on its state: `_analyze_genexpr_function` hands them
    to the enclosing one, which a trial rolls back."""
    fs = ctx.func
    if _is_genexpr(fs):
        return
    body, fs.body_settled = fs.body_settled, IdentityMap()
    merge_settled(ctx.module_settled, body)


def merge_settled(into: SettledTable, held: SettledTable) -> None:
    for holder, roles in held.items():
        entry = into.get(holder)
        if entry is None:
            into[holder] = {role: dict(paths) for role, paths in roles.items()}
            continue
        for role, paths in roles.items():
            entry.setdefault(role, {}).update(paths)


def settle_slots(table: SettledTable,
                 resolve: Callable[[TpyType], TpyType]) -> None:
    """Every entry's pending leaves resolved, before the cells are dropped
    (`LocalTypeDeduction.settled_slot`)."""
    for roles in table.values():
        for paths in roles.values():
            for p, s in list(paths.items()):
                # A literal's own type as the slot names none: `own_type`'s.
                if isinstance(s.slot, _LIT) or s.slot == UNDECIDED:
                    continue
                t = resolve(s.slot)
                if t is not s.slot:
                    paths[p] = s._replace(slot=t)


def drop_stranded(ctx: 'SemanticContext') -> None:
    """The constants context's state never settles: its records go to the
    module table as they are."""
    fs = ctx.func
    if fs is not None and fs.body_settled:
        merge_settled(ctx.module_settled, fs.body_settled)
        fs.body_settled = IdentityMap()


# ---------------------------------------------------------------- the walker

def _roles(node: Any) -> list[str]:
    return [r for r in ELEMENT_ARG if hasattr(node, r)]


def _element(slot: TpyType, role: str) -> TpyType | None:
    """The element slot `role` of a container literal fills at `slot`
    (an Optional's payload), Own peeled."""
    s = peel(slot)
    if isinstance(s, OptionalType):
        s = peel(s.inner)
    t = element_slot(s, (role, 0))
    return unwrap_own(t) if t is not None else None


def _undecided(slot: TpyType) -> bool:
    s = peel(slot)
    if isinstance(s, OptionalType):
        s = peel(s.inner)
    if contains_type_param(s):
        return False
    return (isinstance(s, (UnionType, AliasRef, RecursiveAliasInstanceType))
            or union_members(s) is not None)


Emit = Callable[[Boundary, Path, Settled], None]


def walk(ctx: 'SemanticContext', node: Any, slot: Any,
         boundary: Boundary, path: Path, emit: Emit, row: str, kind: Kind, *,
         containers: bool = True, scalars: bool = True,
         selects: bool = False) -> None:
    """THE element walker: `node` enters `slot` at `boundary` / `path`;
    each literal in it is emitted at the slot it takes -- a tuple literal
    per element (at a non-tuple slot, its own element types), a container
    literal per element at its own element boundary (`element_slot`), a
    union element slot undecided."""
    if slot is None:
        return
    cast = cast_of(node)
    node = peel_source(node)
    if literal_valued(ctx, node):
        if scalars:
            if _undecided(slot):
                emit(boundary, path, Settled(node, UNDECIDED, row, kind,
                                             peel(slot)))
            else:
                emit(boundary, path, Settled(node, slot, row, kind, cast=cast))
        return
    if isinstance(node, TpyTupleLiteral):
        s = peel(slot)
        if isinstance(s, OptionalType):
            s = peel(s.inner)
        if not isinstance(s, TupleType):
            own = ctx.expr_types.get(node)
            s = peel(own) if own is not None else None
            if not isinstance(s, TupleType):
                return
        elif scalars and is_literal_tuple(ctx, node):
            emit(boundary, path, Settled(node, s, row, kind))
        for j, el in enumerate(node.elements):
            if j < len(s.element_types):
                walk(ctx, el, s.element_types[j], boundary, path + (j,),
                     emit, row, kind, containers=containers, scalars=scalars,
                     selects=selects)
        return
    if selects and isinstance(node, TpyIfExpr):
        for arm in (node.then_expr, node.else_expr):
            walk(ctx, arm, slot, boundary, path, emit, row, kind,
                 containers=containers, scalars=scalars, selects=selects)
        return
    if containers:
        _walk_elements(ctx, node, slot, emit, row, kind)


def _walk_elements(ctx: 'SemanticContext', node: Any, built: TpyType,
                   emit: Emit, row: str, kind: Kind) -> None:
    """Each element of container literal / comprehension `node` at the
    element slot of `built`, under its own element boundary."""
    for role in _roles(node):
        elem = _element(built, role)
        if elem is None:
            continue
        items = getattr(node, role)
        if not isinstance(items, list):
            walk(ctx, items, elem, boundary_of(node, role), (), emit, row,
                 kind)
            continue
        for i, el in enumerate(items):
            if el is not None:
                walk(ctx, el, elem, boundary_of(node, role, i), (), emit, row,
                     kind)


def _table_sink(ctx: 'SemanticContext', standing: bool) -> Emit:
    return lambda b, p, st: write(ctx, b, p, st, standing=standing)


def record_value(ctx: 'SemanticContext', boundary: Boundary | None, e: Any,
                 slot: Any, path: Path = (), *, row: str, kind: Kind,
                 stands: bool = False, containers: bool = True) -> None:
    """`e` (a literal, a tuple or container literal of them) enters `slot`
    at `boundary` / `path`."""
    if boundary is not None:
        walk(ctx, e, slot, boundary, path, _table_sink(ctx, stands), row,
             kind, containers=containers)


def settle_record(ctx: 'SemanticContext', boundary: Boundary | None,
                  source: Any, slot: Any, path: Path = (), *,
                  row: str, kind: Kind) -> None:
    """One literal-valued `source` at `slot` (no walk, no union test: the
    decider gave the member)."""
    if boundary is not None and slot is not None and literal_valued(ctx, source):
        write(ctx, boundary, path,
              Settled(peel_source(source), slot, row, kind,
                      cast=cast_of(source)), standing=False)


def record_elements(ctx: 'SemanticContext', node: Any, built: TpyType | None,
                    *, row: str) -> None:
    """The elements of container literal / comprehension `node` at the
    container type `built` resolved them to (a gap write)."""
    if built is not None:
        _walk_elements(ctx, peel_source(node), built, _table_sink(ctx, False),
                       row, Kind.RESOLUTION)


def record_natural(ctx: 'SemanticContext', boundary: Boundary, e: Any,
                   row: str, kind: Kind) -> None:
    """A position with no slot: the literal's own type (a tuple: its
    elements at their own)."""
    t = ctx.expr_types.get(peel_source(e))
    if t is not None:
        walk(ctx, e, t, boundary, (), _table_sink(ctx, False), row, kind,
             containers=False)


# ---------------------------------------------------------------- the carrier

def note_literal(landing: Any, source: Any, actual: TpyType,
                 expected: TpyType) -> None:
    """The slot the check offers a literal-typed value, noted on the
    check's landing (the innermost recursion notes last; a member the union
    arm lands keeps the union it came from as `via`)."""
    if source is not None:
        landing.source = source
    src = peel_source(landing.source)
    if (isinstance(src, TpyTupleLiteral)
            and (_has_literal(actual) or _holds_cast_literal(src))):
        landing.undo.append((landing.path, landing.settled.get(landing.path)))
        landing.settled[landing.path] = Settled(src, expected, "A", Kind.CHECK)
        return
    # A `cast(T, 5)` hands its literal (or fold) to the slot the cast meets.
    if src is None or not (is_number_literal_type(actual)
                           or _is_cast_literal(landing.source)):
        return
    old = landing.settled.get(landing.path)
    via = None
    if old is not None and old.source is src:
        via = old.via if old.via is not None else (
            old.slot if isinstance(peel(old.slot), (UnionType, OptionalType))
            else None)
    landing.undo.append((landing.path, old))
    landing.settled[landing.path] = Settled(
        src, expected, "A", Kind.CHECK, via, cast_of(landing.source))


def note_elements(ctx: 'SemanticContext', landing: Any, source: Any,
                  expected: TpyType) -> None:
    """A container literal / repeat (or a select of them) the check
    accepted WHOLE at a container slot: each element at the slot's element
    type, noted on the landing, which `register_settled` writes under its own
    element boundary."""
    node = peel_source(source if source is not None else landing.source)
    if node is None or isinstance(node, TpyTupleLiteral):
        return
    walk(ctx, node, expected, Boundary(node, ("whole", None)), (),
         lambda b, p, st: landing.elements.append((b, p, st)), "3a",
         Kind.CHECK, scalars=False, selects=True)


def snapshot(landing: Any) -> tuple[int, int] | None:
    if landing is None:
        return None
    return len(landing.undo), len(landing.elements)


def restore(landing: Any, snap: tuple[int, int]) -> None:
    """The notes made since `snap` do not survive (undo to the mark)."""
    mark, n = snap
    while len(landing.undo) > mark:
        path, old = landing.undo.pop()
        if old is None:
            landing.settled.pop(path, None)
        else:
            landing.settled[path] = old
    del landing.elements[n:]


def register_settled(ctx: 'SemanticContext', boundary: Boundary | None,
                     landing: Any, source: Any = None,
                     actual: Any = None) -> None:
    """`check_type_compatible`'s records, at every step but a caller's
    query (`write`): the element notes, then the boundary's entry replaced
    whole by the carrier's notes, and each scalar leaf of a tuple literal no
    note reached at the accepted tuple's element type."""
    if boundary is None or ctx.at_query:
        return
    for b, p, st in landing.elements:
        if st.slot == UNDECIDED:
            old = recorded(ctx, b, p)
            if old is not None and old.via is not None and old.via == st.via:
                continue  # decided per element at this same union slot
        write(ctx, b, p, st, standing=True)
    paths = {p: s for p, s in landing.settled.items()
             if literal_valued(ctx, s.source)
             or (isinstance(s.source, TpyTupleLiteral)
                 and isinstance(peel(s.slot), (TupleType, OptionalType)))}
    src = peel_source(source)
    if isinstance(src, TpyTupleLiteral) and actual is not None:
        def fill(b: Boundary, p: Path, st: Settled) -> None:
            if p not in paths and not any(q[:len(p)] == p for q in paths):
                paths[p] = st._replace(row="A-tuple")
        walk(ctx, src, actual, boundary, (), fill, "A-tuple", Kind.CHECK,
             containers=False)
    roles = place_table(ctx).get(boundary.holder)
    if roles is not None:
        roles.pop(boundary.role, None)
    for p, st in paths.items():
        write(ctx, boundary, p, st, standing=True)


def note_into_any(ctx: 'SemanticContext', expr: Any, payload: TpyType) -> None:
    """A value boxed into Any: the elements of every container literal in
    it at the payload type the INTO_ANY conversion decided. A tuple's own
    scalar elements are `register_settled`'s (one writer per element)."""
    if ctx.at_query:
        return
    node = peel_source(expr)
    walk(ctx, node, payload, Boundary(node, ("whole", None)), (),
         _table_sink(ctx, True), "C-any", Kind.CHECK, scalars=False)


# ---------------------------------------------------------------- operators

def _operand_type(ctx: 'SemanticContext', rb: Any, receiver: bool,
                  side: Any) -> TpyType | None:
    slot = rb.operand_slot(receiver)
    if slot is None and not receiver:
        return ctx.expr_types.get(peel_source(side))
    return slot


def landed(ctx: 'SemanticContext', b: Boundary, path: Path = ()) -> bool:
    """The check already received this operand (a dunder argument): its
    record is the check's."""
    return check_stands(ctx, recorded(ctx, b, path))


def record_operator(ctx: 'SemanticContext', expr: TpyBinOp,
                    late: bool = False) -> None:
    """An arithmetic operator: a literal operand enters the method the
    operator runs. Comparisons and `in` are read from `ctx.operations` at
    body settle (`record_comparisons`); a fold's parts get none."""
    op = expr.op
    if op in ("&&", "||", "is", "is not", "in", "not in") or op in COMPARE_OPS:
        return
    if is_fold(expr, ctx.literal_constants):
        return
    lt, rt = ctx.expr_types.get(expr.left), ctx.expr_types.get(expr.right)
    if not late and any(isinstance(peel(t), PendingNumType)
                        for t in (lt, rt) if t is not None):
        return  # decided when the pending side settles (`_resolve_binop_late`)
    rb = expr.resolved_binop
    for role, side in (("left", expr.left), ("right", expr.right)):
        b = boundary_of(expr, role)
        if not literal_valued(ctx, side) or landed(ctx, b):
            continue
        if rb is not None:
            settle_record(ctx, b, side, _operand_type(
                ctx, rb, rb.receiver_of(expr.left, expr.right) is side, side),
                row="F", kind=Kind.GAP)


def record_aug(ctx: 'SemanticContext', stmt: Any) -> None:
    """An augmented assignment's operand enters the method that
    runs (in-place: its parameter; binary: its side)."""
    value = stmt.value
    if not literal_valued(ctx, value):
        return
    rb = getattr(stmt, "resolved_binop", None)
    ri = getattr(stmt, "resolved_inplace", None)
    if rb is not None:
        slot = _operand_type(ctx, rb, rb.receiver_of(stmt.target, value) is value,
                             value)
    elif ri is not None:
        slot = _operand_type(ctx, ri, False, value)
    else:
        return  # the check landed it (carrier)
    b = boundary_of(stmt, "value")
    if not landed(ctx, b):
        settle_record(ctx, b, value, slot, row="G", kind=Kind.GAP)


# ---------------------------------------------------------------- comparisons
# A literal operand takes the parameter of the method the comparison runs,
# as a call argument does: read from the record `OperationRecorder` keeps of
# each operation once the body settled, one walk over its comparison tree.

class _Side(NamedTuple):
    expr: Any
    boundary: Boundary
    path: Path

    def child(self, j: int) -> '_Side | None':
        e = peel_source(self.expr)
        if isinstance(e, TpyTupleLiteral) and j < len(e.elements):
            return _Side(e.elements[j], self.boundary, self.path + (j,))
        return None


def _leaf(ctx: 'SemanticContext', cmp: Any, side: _Side | None,
          on_left: bool) -> None:
    if side is None or landed(ctx, side.boundary, side.path):
        return
    home = None
    if cmp.how is CompareHow.METHOD and cmp.call is not None:
        rb = cmp.call
        home = _operand_type(ctx, rb, rb.receiver_of(True, False) is on_left,
                             side.expr)
    if home is None:
        home = ctx.expr_types.get(peel_source(side.expr))
    walk(ctx, side.expr, home, side.boundary, side.path,
         _table_sink(ctx, False), "H:" + cmp.how.name, Kind.GAP,
         containers=False)


def _walk_cmp(ctx: 'SemanticContext', cmp: Any, left: _Side | None,
              right: _Side | None) -> None:
    if cmp.how is CompareHow.OPTIONAL and cmp.parts:
        _walk_cmp(ctx, cmp.parts[0], left, right)
    elif cmp.how is CompareHow.ELEMENTS:
        for j, part in enumerate(cmp.parts or cmp.order_parts):
            _walk_cmp(ctx, part, left.child(j) if left else None,
                      right.child(j) if right else None)
    else:
        _leaf(ctx, cmp, left, True)
        _leaf(ctx, cmp, right, False)


def record_comparisons(ctx: 'SemanticContext', nodes: list) -> None:
    """Every comparison / membership operand among `nodes`, from
    `ctx.operations` (a part has the element on the left, the needle on
    the right)."""
    for node in nodes:
        if not isinstance(node, TpyBinOp) or node.op in ("is", "is not"):
            continue
        cmp = ctx.operations.get(node)
        if cmp is None:
            continue
        left = _Side(node.left, boundary_of(node, "left"), ())
        right = _Side(node.right, boundary_of(node, "right"), ())
        if node.op not in ("in", "not in"):
            _walk_cmp(ctx, cmp, left, right)
        elif cmp.how is CompareHow.METHOD:
            # The test is the haystack's `__contains__` call: the needle is
            # its argument, where the check's record follows it.
            if node.contains_call is not None:
                left = _Side(node.left, param_boundary(node.contains_call, 0),
                             ())
            _leaf(ctx, cmp, left, True)
        elif cmp.how is CompareHow.ELEMENTS:
            for i, part in enumerate(cmp.parts):
                needle = _Side(node.left, Boundary(node, ("operands", i)), ())
                _walk_cmp(ctx, part, right.child(i), needle)
        elif cmp.how is CompareHow.ITERATE and cmp.parts:
            _walk_cmp(ctx, cmp.parts[0], None, left)
        else:
            _leaf(ctx, cmp, left, False)


# ---------------------------------------------------------------- positions

def record_store_parts(ctx: 'SemanticContext', site: Any, n_args: int,
                       args_at: dict, parts: dict, types: dict) -> None:
    """An entry stored into a pending container by a call of
    `n_args` arguments; each part's literal at the type the store decided
    (its cell part, the part a seed or a join gave). A gap write at the
    argument's boundary."""
    for step, (_t, arg) in parts.items():
        if step in args_at and types.get(step) is not None:
            record_value(ctx, store_boundary(site, args_at[step], n_args),
                         arg, types[step], row="D'-ins", kind=Kind.GAP)


def store_boundary(site: Any, i: int, n: int) -> Boundary:
    """The boundary of argument `i` of `n` a store hands a pending
    container: a method's parameter; for `d[k] = v` the key's and the
    value's own boundaries, the ones the check writes (one per literal)."""
    if isinstance(site, TpyAssign):
        if i == n - 1:
            return Boundary(site, ("value", None))
        return subscript_boundary(site.target, SubscriptDunder.SET.value, i)
    return param_boundary(site, i)


def record_test(ctx: 'SemanticContext', expr: Any) -> None:
    """A truth-tested value: no slot, natural (yields to a slot record); a
    tuple literal's elements at their own types."""
    src = peel_source(expr)
    if literal_valued(ctx, src) or isinstance(src, TpyTupleLiteral):
        record_natural(ctx, Boundary(src, ("test", None)), expr, "P-test",
                       Kind.NO_SLOT)


def record_after_expr(ctx: 'SemanticContext', expr: Any) -> None:
    """The positions with no slot (natural), a unary operand (the method's
    receiver), and the elements of a comprehension or a lazy repeat no slot
    converts."""
    if any(n is expr for n in ctx.truth_leaves):
        record_test(ctx, expr)
    if isinstance(expr, TpyUnaryOp):
        if expr.op in ("!", "not"):
            if not any(n is peel_source(expr.operand) for n in ctx.truth_leaves):
                record_natural(ctx, boundary_of(expr, "operand"), expr.operand,
                               "P-not", Kind.NO_SLOT)
        elif (not is_fold(expr, ctx.literal_constants)
              and literal_valued(ctx, expr.operand)):
            ru = expr.resolved_unaryop
            settle_record(ctx, boundary_of(expr, "operand"), expr.operand,
                          ru.receiver_type if ru is not None else None,
                          row="F-unary", kind=Kind.GAP)
    elif isinstance(expr, TpySubscript):
        if isinstance(expr.index, TpySlice):
            record_after_expr(ctx, expr.index)
        ot = ctx.expr_types.get(expr.obj)
        if ot is not None and isinstance(peel(ot), TupleType):
            record_natural(ctx, boundary_of(expr, "index"), expr.index,
                           "N-index", Kind.GAP)
            if isinstance(peel_source(expr.obj), TpyTupleLiteral):
                record_natural(ctx, boundary_of(expr, "obj"), expr.obj,
                               "N-obj", Kind.GAP)
    elif isinstance(expr, TpySlice):
        for f in ("lower", "upper", "step"):
            v = getattr(expr, f, None)
            if v is not None:
                record_natural(ctx, boundary_of(expr, f), v, "N-slice",
                               Kind.GAP)
    elif isinstance(expr, TpyListRepeat):
        record_natural(ctx, boundary_of(expr, "count"), expr.count, "N-count",
                       Kind.GAP)
        rt = ctx.expr_types.get(expr)
        if rt is not None and isinstance(peel(rt), ListRepeatType):
            record_elements(ctx, expr, rt, row="C")
    elif isinstance(expr, (TpyListComprehension, TpySetComprehension,
                           TpyDictComprehension)):
        record_elements(ctx, expr, ctx.expr_types.get(expr), row="C")
    elif isinstance(expr, TpyFString):
        for i, v in enumerate(expr.parts):
            inner = getattr(v, "expr", None)
            if inner is not None:
                record_natural(ctx, boundary_of(expr, "parts", i), inner,
                               "P-fstr", Kind.NO_SLOT)


# ---------------------------------------------------------------- reads

def record_reads(ctx: 'SemanticContext', root: Any,
                 resolve: Callable[[TpyType], TpyType]) -> None:
    """Every expression under `root` typed by a literal or a pending type
    that is not itself a literal-valued source -- a read, a call over
    pending operands -- gets its settled type, resolved before the cells
    are dropped, kept beside the written type (one walk per body, nested
    bodies included). A nested body settles first: an answer it left open
    is replaced here, a settled one stands; the same body settled again
    answers anew. A fact of the settled body, not of a slot step: written
    whatever slot the body settled at."""
    if root is None or not is_parse_node(root):
        return
    stack, seen = [root], IdentitySet()
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        stack.extend(x for _f, x in field_nodes(n))
        if not isinstance(n, TpyExpr) or literal_valued(ctx, n):
            continue
        t = ctx.expr_types.get(n)
        if t is None:
            continue
        b = Boundary(n, READ)
        old = recorded(ctx, b)
        if old is None:
            # A nested body's, settled with the cells that decided it.
            done = _module_read(ctx, b)
            if done is not None and not unsettled(done.slot):
                continue
            old = done
        if old is not None or unsettled(t):
            write(ctx, b, (), Settled(n, resolve(t), "read", Kind.READ),
                  standing=True, gated=False)


def unsettled(t: TpyType) -> bool:
    """`t` still holds a pending leaf (a pending view included) or a
    literal type."""
    return (contains_pending_leaf(t) or isinstance(t, PendingViewType)
            or nests_pending_view(t) or _has_literal(t))


def _has_literal(t: TpyType) -> bool:
    t = peel(t)
    return isinstance(t, _LIT) or any(_has_literal(i) for i in t.inner_types())


# ---------------------------------------------------------------- publish

class Missing(NamedTuple):
    """A record with no settled type, and why."""
    why: str


class Entry(NamedTuple):
    """A published record: the literal's settled type at one boundary and
    path (`Missing` where it has none), the writer's row and kind, and
    `via`."""
    source: Any
    type: 'TpyType | Missing'
    row: str
    kind: Kind
    via: Any = None


@dataclasses.dataclass(frozen=True, eq=False)
class SettledTypes:
    """A module's settled types (`TpyModule.settled_types`).

    `entries`: holder -> {role: {path: Entry}}. `by_source`: literal-valued
    source -> its entries as (holder, role, path, Entry), a no-slot record
    dropped where the source has a slot record. `reads`: the settled type
    of each expression typed by a literal or a pending type. `twins`: a
    written default node -> the committed nodes its landings analyzed (a
    copy, or for a folded default the value the materialization wrote);
    `folded`: the written defaults of the second kind, whose nodes are
    parts of the written root. `fills`: a written default node -> the
    copies the module's calls filled for it, each received at its call."""
    entries: IdentityMap
    by_source: IdentityMap
    reads: IdentityMap
    twins: IdentityMap
    folded: IdentitySet
    fills: IdentityMap

    def values(self) -> Any:
        """Per holder its records by role, as a module's other tables
        (`explain` counts them)."""
        return self.entries.values()


def natural(ctx: 'SemanticContext', source: Any) -> TpyType | None:
    t = ctx.expr_types.get(peel_source(source))
    t = peel(t) if t is not None else None
    if isinstance(t, IntLiteralType):
        return ctx.default_int_for_literal(t)
    if isinstance(t, FloatLiteralType):
        return FLOAT
    return t


def own_type(ctx: 'SemanticContext', st: Settled) -> TpyType | None:
    """The type a literal takes where its slot names no number type: the
    outermost cast's where that holds the value, else the literal's own. A
    position with no slot at all (`Kind.NO_SLOT`: print, a truth test) reads
    the bare token, which a cast between int types leaves as it is."""
    t = peel(st.cast) if st.cast is not None else None
    if (t is None or isinstance(_holding(ctx, t, st.source), Missing)
            or not (is_any_float_type(t) or st.kind is not Kind.NO_SLOT
                    and (is_fixed_int_type(t) or is_big_int_type(t)))):
        return natural(ctx, st.source)
    return t


def _boxed(ctx: 'SemanticContext', st: Settled) -> TpyType | None:
    """The type a literal boxed into Any is stored at; where the box leaves
    it to the token (`cast(int, 41)`), the literal's own."""
    own = own_type(ctx, st) if st.cast is not None else None
    t = own if own is not None else ctx.expr_types.get(st.source)
    stored = any_stored_type(peel(t)) if t is not None else None
    return stored if stored is not None else natural(ctx, st.source)


def literal_at(ctx: 'SemanticContext', st: Settled) -> 'TpyType | Missing':
    """The settled type of a recorded literal (or tuple of them)."""
    slot, source = st.slot, st.source
    if slot == UNDECIDED:
        return Missing(UNDECIDED)
    if isinstance(source, TpyTupleLiteral):
        s = peel(slot)
        if isinstance(s, OptionalType):
            s = peel(s.inner)
        # A leaf the slot leaves a literal (a comparison's) is at its own type.
        s = resolve_int_literals(s, ctx.default_int_for_literal)
        if isinstance(s, TupleType) and not unsettled(s):
            return s
        return Missing(f"tuple slot {s}")
    s = peel(slot)
    if isinstance(s, LiteralType):
        s = s.base_type
    if isinstance(s, OptionalType):
        return literal_at(ctx, st._replace(slot=s.inner))
    if isinstance(s, AnyType):
        return _boxed(ctx, st)  # type: ignore[return-value]
    if isinstance(s, _LIT):
        return _holding(ctx, own_type(ctx, st), source)
    if is_fixed_int_type(s) or is_big_int_type(s) or is_any_float_type(s):
        return _holding(ctx, s, source)
    if isinstance(s, TypeParamRef) or contains_type_param(s):
        return s
    if contains_pending_leaf(s):
        return Missing(f"pending {s}")
    if isinstance(s, (UnionType, TupleType)) or s.inner_types():
        return Missing(f"slot {s}")
    return own_type(ctx, st)  # type: ignore[return-value]


def _holding(ctx: 'SemanticContext', t: Any, source: Any) -> 'TpyType | Missing':
    """Parity invariant: an int record at a fixed width holds its value."""
    lit = ctx.expr_types.get(peel_source(source))
    lit = peel(lit) if lit is not None else None
    if (isinstance(lit, IntLiteralType) and lit.value is not None
            and is_fixed_int_type(t) and not int_literal_fits_fixed_int(lit, t)):
        return Missing(f"{t} cannot hold {lit.value}")
    return t


def _add(table: IdentityMap, key: Any, value: Any) -> None:
    lst = table.get(key)
    if lst is None:
        table[key] = [value]
    elif not any(v is value for v in lst):
        lst.append(value)


def default_twins(ctx: 'SemanticContext') -> tuple[IdentityMap, IdentitySet]:
    """Each written default node of the module -> the committed nodes its
    landings analyzed, by each landing's pairs; and the written roots its
    landings folded."""
    twins: IdentityMap = IdentityMap()
    folded: IdentitySet = IdentitySet()
    for role in SlotKind:
        for _owner, _key, landing in ctx.default_landings.of_role(role):
            if (landing.module != ctx.module_name or landing.default is None
                    or not landing.pairs):
                continue
            for written, copied in landing.pairs.items():
                _add(twins, written, copied)
            if landing.folded:
                folded.add(landing.default)
    return twins, folded


def default_fills(ctx: 'SemanticContext') -> IdentityMap:
    """Each written default node -> the copies the module's committed
    calls filled for it (`SemanticContext.default_fills`)."""
    fills: IdentityMap = IdentityMap()
    for root, pairs in ctx.default_fills.items():
        if root in ctx.filled_defaults:
            for written, copied in pairs.items():
                _add(fills, written, copied)
    return fills


def _drop_stale_holders(module: TpyModule, entries: IdentityMap,
                        by_source: IdentityMap) -> None:
    """A lambda analyzed twice rebuilds nodes over its literals (a chained
    comparison's desugaring, a vararg pack), and the first ones keep their
    records: where one of a literal's holders is in the module's tree, only
    such holders count, in both tables. Where none is (a class constant's
    initializer hangs off its field) every record stands."""
    if all(len({id(r[0]) for r in recs}) == 1 for recs in by_source.values()):
        return
    live: IdentitySet = IdentitySet()
    stack = [*module.top_level_stmts, *module.functions,
             *(m for r in module.all_records() for m in r.methods)]
    while stack:
        n = stack.pop()
        if n not in live:
            live.add(n)
            stack.extend(x for _f, x in field_nodes(n))
    for src, recs in list(by_source.items()):
        kept = [r for r in recs if r[0] in live]
        if not kept or len(kept) == len(recs):
            continue
        by_source[src] = kept
        for holder, role, path, _e in recs:
            if holder in live:
                continue
            roles = entries[holder]
            del roles[role][path]
            if not roles[role]:
                del roles[role]
            if not roles:
                del entries[holder]


@provides(TpyModule.settled_types)
def publish_settled_types(ctx: 'SemanticContext', module: TpyModule) -> None:
    entries: IdentityMap = IdentityMap()
    by_source: IdentityMap = IdentityMap()
    reads: IdentityMap = IdentityMap()
    for holder, roles in ctx.module_settled.items():
        out: dict[Role, dict[Path, Entry]] = {}
        for role, paths in roles.items():
            if role == READ:
                reads[holder] = paths[()].slot
                continue
            got = out[role] = {}
            for p, s in paths.items():
                e = Entry(s.source, literal_at(ctx, s), s.row,
                          s.kind, s.via)
                got[p] = e
                lst = by_source.get(s.source)
                if lst is None:
                    lst = by_source[s.source] = []
                lst.append((holder, role, p, e))
        if out:
            entries[holder] = out
    _drop_stale_holders(module, entries, by_source)
    for src, lst in list(by_source.items()):
        slotted = [r for r in lst if r[3].kind is not Kind.NO_SLOT]
        if slotted and len(slotted) < len(lst):
            by_source[src] = slotted
    TpyModule.settled_types.publish(module, SettledTypes(
        entries, by_source, reads, *default_twins(ctx), default_fills(ctx)))


# ---------------------------------------------------------------- read side

class SettledMissing(Exception):
    """A literal-valued expression with no settled type (none recorded, an
    undecided union element, a record that cannot hold the literal)."""


class SettledDisagree(Exception):
    """A literal whose slots settle it to different types: read it per
    boundary (`settled_at`)."""


class SettledFolded(Exception):
    """A part of a folded constant: the root (`folded_into`) is the value."""

    def __init__(self, root: TpyExpr) -> None:
        super().__init__(root)
        self.root = root


class OperandTypes(NamedTuple):
    left: 'TpyType | None'
    right: 'TpyType | None'


def _types_of(entries: list, e: Any) -> TpyType:
    types: dict[str, TpyType] = {}
    for _h, _r, _p, entry in entries:
        if isinstance(entry.type, Missing):
            raise SettledMissing(f"{e}: {entry.type.why}")
        types[str(entry.type)] = entry.type
    if len(types) > 1:
        raise SettledDisagree(f"{e}: {sorted(types)}")
    return next(iter(types.values()))


def folded_into(module: TpyModule, e: Any, parent_of: Callable[[Any], Any]
                ) -> TpyExpr | None:
    """The outermost fold `e` is a part of, climbing the parents the reader
    walks (`parent_of`, coercions seen through), or None. A written default
    its landing folded (`folded`) is the root of every node in it."""
    folded = module.settled_types.folded
    root, cur, in_fold = None, e, True
    while (p := parent_of(cur)) is not None:
        cur = p
        if not isinstance(p, TpyExpr):
            break  # no fold and no default's expression goes past it
        if isinstance(p, TpyCoerce):
            continue
        if p in folded:
            return p
        in_fold = in_fold and is_fold(p)
        if in_fold:
            root = p
        elif not folded:
            break
    return root


def records_of(st: 'SettledTypes', e: Any, *, fills: bool = False) -> list:
    """`e`'s records, and those of each copy a landing (and, under `fills`,
    a call) analyzed for it when `e` is a written default."""
    out = list(st.by_source.get(e, ()))
    copies = [*st.twins.get(e, ()), *(st.fills.get(e, ()) if fills else ())]
    for c in copies:
        out.extend(st.by_source.get(c, ()))
    return out


def final_type(module: TpyModule, e: Any,
               parent_of: 'Callable[[Any], Any] | None' = None) -> TpyType:
    """What `e` settles to: a literal-valued source by its records (raises
    SettledMissing / SettledDisagree), a fold part raises SettledFolded, a
    written default reads its landings' copies, any other expression its
    recorded read type."""
    st = module.settled_types
    e = peel_source(e)
    entries = records_of(st, e)
    if entries:
        return _types_of(entries, e)
    if parent_of is not None:
        root = folded_into(module, e, parent_of)
        if root is not None:
            raise SettledFolded(root)
    reads = {str(r): r for r in (st.reads.get(n)
                                 for n in (e, *st.twins.get(e, ())))
             if r is not None}
    if len(reads) > 1:
        raise SettledDisagree(f"{e}: {sorted(reads)}")
    if reads:
        return next(iter(reads.values()))
    raise SettledMissing(f"{e}: no record")


def expr_type(module: TpyModule, e: Any,
              parent_of: 'Callable[[Any], Any] | None',
              type_of: Callable[[Any], 'TpyType | None']) -> TpyType:
    """The type of any expression `e`: where its source (`peel_source`) is
    literal-valued, or a tuple literal a slot settled, or `e`'s analyzed type
    (`type_of`, sema's expression types) is still `unsettled`, by
    `final_type` -- its SettledMissing / SettledDisagree / SettledFolded
    propagate; any other by its analyzed type, which is final -- the call's
    own for a cast of another value (`cast(int64, x8)`) or a call replaced by
    an expansion, which sema may not have analyzed (a folded `isinstance`).
    Sema analyzes a written default in its landings' copies only: its type
    is theirs. Never None: an expression with no type raises
    SettledMissing."""
    src = peel_source(e)
    while isinstance(e, TpyCoerce) and e is not src:
        e = e.expr
    st = module.settled_types
    types = {str(t): t for n in (e, *st.twins.get(e, ()))
             if (t := type_of(n)) is not None}
    if (not types or is_literal_source(src, type_of)
            or any(unsettled(t) for t in types.values())
            or (isinstance(src, TpyTupleLiteral)
                and records_of(st, src))):
        return final_type(module, src, parent_of)
    if len(types) > 1:
        raise SettledDisagree(f"{e}: {sorted(types)}")
    return next(iter(types.values()))


def settled_at(module: TpyModule, e: Any, boundary: Boundary) -> TpyType:
    """`e`'s settled type at one boundary: a written default's at a
    landing's or at a call that filled it."""
    st = module.settled_types
    e = peel_source(e)
    entries = [r for r in records_of(st, e, fills=True)
               if r[0] is boundary.holder and r[1] == boundary.role]
    if not entries:
        raise SettledMissing(f"{e}: no record at {boundary.role}")
    return _types_of(entries, e)


def operand_types(module: TpyModule, op: TpyBinOp) -> OperandTypes:
    """The settled type of each literal operand of `op` at the operator
    (None for an operand with no record: it keeps its analyzed type). A
    membership needle the explicit `__contains__` call receives has its
    record at that call; a needle tested against a tuple literal's
    elements one record per element pair, which must agree (else
    SettledDisagree)."""
    def side(e: Any, *boundaries: Boundary) -> 'TpyType | None':
        for b in boundaries:
            try:
                return settled_at(module, e, b)
            except SettledMissing:
                pass
        return module.settled_types.reads.get(peel_source(e))
    haystack = peel_source(op.right)
    if op.op in ("in", "not in") and isinstance(haystack, TpyTupleLiteral):
        needle = peel_source(op.left)
        pairs = [r for r in module.settled_types.by_source.get(needle, ())
                 if r[0] is op and r[1][0] == "operands"]
        if pairs:
            return OperandTypes(_types_of(pairs, needle),
                                side(op.right, boundary_of(op, "right")))
    left = [boundary_of(op, "left")]
    if op.contains_call is not None:
        left.append(param_boundary(op.contains_call, 0))
    return OperandTypes(side(op.left, *left),
                        side(op.right, boundary_of(op, "right")))
