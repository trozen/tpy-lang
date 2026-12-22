"""The storage-write decider: every slot write of a value -- a hoisted or
rebound local's storage of its own, an Optional or union local, a walrus,
a resumable frame's field, a module global's static slot -- asks
`decide_write` how the value lands (`WriteStamp`), and a relocating landing
of a value that is not movable (`@nomove`, the MOVE fact of
`typesys.storage_move`) is refused here, at the one place it is decided.
Assign vs rebuild is not decided here: `::tpy::slot_write` picks it per
payload type in C++."""

from __future__ import annotations

import os

from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import TYPE_CHECKING

from ...codegen_cpp.context import SlotWriteRefused
from ...coercions import OperandStorage, coercion_rule
from ...compilation_context import get_current_compiler
from ...resumable_shape import ResumableShape
from ...sema.init_effects import InitEffects, init_has_effects
from ...parse.nodes import (TpyForEach, TpyIf, TpyMatch, TpyTry, TpyWhile,
                            TpyWith)
from ...diagnostics import Diagnostic, DiagnosticLevel, SemanticError
from ...sema.trait_chain import build_chain, render_chain
from ...typesys import (MoveVerdict, OptionalType, OwnType, PtrType,
                        ResultPosition, ResultRepresentation, TpyType,
                        TupleType, classify_result_representation,
                        placeholder_suffix,
                        returns_cpp_reference_shape,
                        storage_move, unwrap_own, unwrap_ref_type,
                        unwrap_send_sync,
                        storage_move_leaf_reason, storage_move_parts,
                        union_or_wrapper_alternatives, unwrap_readonly)
from .predicates import copy_call_arg
from ..nodes import (SlotLift, THIRArrayComprehension, THIRBinOp,
                     THIRBytesLiteral, THIRCall, THIRCharLiteral, THIRCoerce,
                     THIRComprehensionBlock, THIRContainerLiteral, THIRCopy,
                     THIRCtorCall, THIRDecayCopy, THIRDefaultConstruct,
                     THIRErrorReturnUnwrap, THIRExpr, THIRFormConvert,
                     THIRIfExpr, THIRListRepeat, THIRLiteral, THIRMethodCall,
                     THIRMove, THIROwnOptRebuild, THIRRecordCopy,
                     THIRStrLiteral, THIRTupleLiteral, THIRUnaryArith,
                     THIRUnionConvert, THIRValueSelect, WriteFill,
                     WriteStamp)

if TYPE_CHECKING:
    from ...parse.nodes import SourceLocation, TpyFunction
    from ...sema.type_ops import TypeOperations
    from ..module import LoweredModule
    from .context import _LowerCtx


class WriteDest(Enum):
    """Where the value lands."""
    # A rebound pointer's or hoisted record's `std::optional` slot.
    OWN_SLOT = auto()
    # A hoist's owning optional, the walrus owned slot, a match capture slot.
    OPT_LOCAL = auto()
    # Sema's IN_PLACE rebind: through the pointer into the old storage.
    IN_PLACE = auto()
    # A pointer-union's value slot (its alternative may change).
    VARIANT = auto()
    # A union's first declaration, built from one alternative.
    UNION_DECL = auto()
    # A `@dynamic` hoisted slot (a value sink: never refused here).
    ADAPTER = auto()
    # A resumable frame's `frame_slot` field.
    FRAME_SLOT = auto()
    # A value-type local or frame field.
    VALUE = auto()
    # A module global's static slot.
    GLOBAL_SLOT = auto()
    # A pointer that only re-points.
    POINTER = auto()
    # A first binding constructed at its declaration.
    DIRECT = auto()


class WriteSource(Enum):
    """What the value is."""
    # A construction, `copy(x)`, any call result returned by value.
    PRVALUE = auto()
    # An xvalue of a named place: a last-use move, a match subject's
    # `std::move`, an `@error_return` unwrap of its try temp.
    RELOCATED = auto()
    # A lent value: a name, an element, a field, a call returning a lent T.
    BORROW = auto()


class WriteRoute(Enum):
    """Which binding form writes, for the refusal's explanation."""
    HOIST_BRANCHES = auto()     # bound in both arms of an if
    REBIND = auto()             # a later value of a bound name
    OPTIONAL = auto()           # `P | None` / union storage
    HOIST_STATEMENT = auto()    # declared ahead of a try / loop / with / match / walrus
    ERROR_RETURN = auto()       # an `@error_return` call's checked result
    FRAME = auto()              # a generator / async frame local
    UNPACK = auto()             # an owned element unpacked out of a tuple
    PENDING_RETURN = auto()     # a return waiting for an awaiting finally
    WITH_ROOT = auto()          # a `with` manager read after the statement


@dataclass(frozen=True)
class WriteReq:
    dest: WriteDest
    held_t: TpyType
    source: WriteSource
    name: str
    loc: 'SourceLocation | None'
    route: WriteRoute
    # The value is a bare brace (`{1, 2}`), which only an assignment takes.
    braced: bool = False
    # A DIRECT / first GLOBAL_SLOT value of the declared type, which C++
    # elides into the storage.
    same_type: bool = True
    # The value is a copy (`copy(x)`), then landed.
    copied: bool = False
    # The statement a HOIST_STATEMENT write was declared ahead of, or a
    # form of the route with an escape of its own (`_HINTS`): "module" at
    # module level, "loop" for a `with` root inside a loop, "async with"
    # for a pending return, "subject" for a match capture.
    statement: str = "statement"
    # A GLOBAL_SLOT's first write.
    first: bool = False
    # The value is an `@error_return` call's checked result, moved out of
    # its try temp.
    checked: bool = False
    # A tuple held in its borrow / result form: its lent elements are
    # pointers, which move nothing (`borrow_tuple_held`).
    borrow_tuple: bool = False


@dataclass(frozen=True)
class OpenSlotMove:
    """A generic body's relocating write of a value whose MOVE depends on a
    type parameter or extent: checked per reachable instantiation."""
    held_t: TpyType
    name: str
    loc: 'SourceLocation | None'
    route: WriteRoute
    statement: str = "statement"
    # An open result's write (`reseat_result<T>`): the instantiation moves
    # the value only where `T` binds an owned value (`Own[X]`); a lent `T`
    # is re-pointed at or copied.
    owned_only: bool = False
    # A `val_or_ptr_t<T>` holder: the instantiation moves the value only
    # where `T` binds a value type; a reference `T` is pointed at.
    value_only: bool = False
    checked: bool = False
    borrow_tuple: bool = False


class Decision:
    """What `decide_write` answers: the stamp, and an obligation where the
    instantiation decides."""
    __slots__ = ("stamp", "obligation")

    def __init__(self, stamp: WriteStamp,
                 obligation: 'OpenSlotMove | None' = None) -> None:
        self.stamp = stamp
        self.obligation = obligation

    @property
    def fill(self) -> WriteFill:
        return self.stamp.fill


def decide_write(req: WriteReq) -> Decision:
    """THE decision of how a value lands in its storage:
    a lent reference type re-points, a lent value type copies, a value of
    the declared type built at a first declaration is elided, every other
    landing relocates the value -- refused for a value that is not
    movable -- and takes the destination's fill."""
    d = req.dest
    held = _moved(unwrap_readonly(req.held_t), req.borrow_tuple)
    if d is WriteDest.POINTER:
        return Decision(WriteStamp(WriteFill.REPOINT))
    if req.source is WriteSource.BORROW:
        # A `frame_slot` cannot be re-pointed: its emplace copies.
        if d is WriteDest.FRAME_SLOT:
            return Decision(WriteStamp(WriteFill.EMPLACE))
        if not held.is_value_type():
            return Decision(WriteStamp(WriteFill.REPOINT))
        if d is WriteDest.GLOBAL_SLOT and req.first:
            return Decision(WriteStamp(WriteFill.DIRECT))
        if d in (WriteDest.OWN_SLOT, WriteDest.OPT_LOCAL):
            return Decision(WriteStamp(
                WriteFill.ASSIGN if req.braced else WriteFill.WRITE))
        return Decision(WriteStamp(WriteFill.ASSIGN))
    if (d is WriteDest.DIRECT or (d is WriteDest.GLOBAL_SLOT and req.first)) \
            and req.same_type and req.source is WriteSource.PRVALUE:
        return Decision(WriteStamp(WriteFill.DIRECT))
    obligation = None
    if d is not WriteDest.ADAPTER:
        verdict = storage_move(held)
        if verdict is MoveVerdict.NOT_MOVABLE:
            raise SlotWriteRefused(refusal_text(req), req.loc)
        if verdict is MoveVerdict.DEPENDS:
            obligation = OpenSlotMove(req.held_t, req.name, req.loc,
                                      req.route, req.statement,
                                      checked=req.checked,
                                      borrow_tuple=req.borrow_tuple)
    return Decision(_fill_of(req), obligation)


def _moved(held: TpyType, borrow_tuple: bool) -> TpyType:
    return borrow_tuple_held(held) if borrow_tuple else held


def _fill_of(req: WriteReq) -> WriteStamp:
    d = req.dest
    if d is WriteDest.VARIANT:
        return WriteStamp(WriteFill.EMPLACE, SlotLift.VARIANT)
    if d in (WriteDest.ADAPTER, WriteDest.FRAME_SLOT):
        return WriteStamp(WriteFill.EMPLACE)
    if d in (WriteDest.VALUE, WriteDest.IN_PLACE):
        return WriteStamp(WriteFill.ASSIGN)
    if d is WriteDest.GLOBAL_SLOT:
        return WriteStamp(WriteFill.ASSIGN if req.held_t.is_value_type()
                          else WriteFill.WRITE)
    if d in (WriteDest.DIRECT, WriteDest.UNION_DECL):
        return WriteStamp(WriteFill.DIRECT)
    return WriteStamp(WriteFill.ASSIGN if req.braced else WriteFill.WRITE)


_HINTS: 'dict[WriteRoute | tuple[WriteRoute, str], tuple[str, str]]' = {
    WriteRoute.HOIST_BRANCHES: (
        "{q} is bound inside the if, so its value moves into storage "
        "declared ahead of the if",
        "bind {q} once, after the if or with a conditional expression "
        "({n} = <value> if <condition> else <other value>)"),
    # A conditional expression does not lower at module level yet.
    (WriteRoute.HOIST_BRANCHES, "module"): (
        "{q} is bound inside the if, so its value moves into storage "
        "declared ahead of the if",
        "bind {q} once, from a function that picks the value "
        "({n} = <function>(<condition>))"),
    WriteRoute.REBIND: (
        "{q} already holds a {t}, so the new value moves into storage of "
        "its own",
        "give the new value a new name"),
    WriteRoute.OPTIONAL: (
        "a {v} | None (or a union holding {v}) holds its value inline, so "
        "the {t} moves into it",
        "the move is what is refused: bind the value to a name of its own "
        "and store that name ({n} = <name>)"),
    # A module global holding a union from a named value does not lower
    # yet (BUGS.md#global-union-from-pointer-slot-global-crash): no escape.
    (WriteRoute.OPTIONAL, "module"): (
        "a {v} | None (or a union holding {v}) holds its value inline, so "
        "the {t} moves into it",
        ""),
    WriteRoute.HOIST_STATEMENT: (
        "{q} is declared ahead of the {s}, so the value moves into its "
        "storage",
        "bind {q} where it is used"),
    # A capture of a fresh match subject takes the subject's value.
    (WriteRoute.HOIST_STATEMENT, "subject"): (
        "{q} captures the match's fresh subject, so the value moves into "
        "its storage",
        "bind the subject to a name first and match that name"),
    WriteRoute.ERROR_RETURN: (
        "{q} receives the result after the call's error check, so the "
        "value moves into it",
        "a call without @error_return binds in place"),
    WriteRoute.UNPACK: (
        "{q} takes its element out of the tuple, so the value moves "
        "into it",
        "read the element where it is used instead of unpacking it"),
    WriteRoute.PENDING_RETURN: (
        "a return inside it hands its value back through the coroutine's "
        "frame, as its finally awaits, so the value moves there",
        "return the value after the try statement"),
    (WriteRoute.PENDING_RETURN, "async with"): (
        "a return inside it hands its value back through the coroutine's "
        "frame, as its exit awaits, so the value moves there",
        "return the value after the `async with` statement"),
    WriteRoute.WITH_ROOT: (
        "the `with` manager is read after the statement through its "
        "target, so it lives in storage declared ahead of it and the "
        "value moves there",
        "construct the manager in the `with` statement itself"),
    # In a loop the storage still holds the last pass's manager, so even
    # one constructed in the statement is built first and moved in.
    (WriteRoute.WITH_ROOT, "loop"): (
        "the `with` manager is read after the loop it runs in through its "
        "target, so each pass's manager moves into storage declared ahead "
        "of the loop",
        "use the target inside the `with` statement"),
    WriteRoute.FRAME: (
        "{q} lives in the {s}'s frame, so the value moves into it",
        "@nomove values cannot be {s} locals"),
}


def refusal_text(req: 'WriteReq | OpenSlotMove', *,
                 where: str | None = None) -> str:
    """The refusal of a relocating write of a non-movable value: what moves
    where, why the binding form moves it, and an escape that exists for
    that form; the chain under it names the part that is not movable.
    `where` names a generic instantiation (`at choose[P] (called at
    main.py:19), T = P`)."""
    held = unwrap_readonly(req.held_t)
    tname = str(held)
    moved = _moved(held, req.borrow_tuple)
    copied = getattr(req, "copied", False)
    statement = req.statement
    shown = display_name(req.name)
    if req.route is WriteRoute.PENDING_RETURN:
        verb = (f"cannot return a {tname} from this async with"
                if statement == "async with"
                else f"cannot return a {tname} from this try")
    elif req.route is WriteRoute.WITH_ROOT:
        verb = f"cannot move a {tname} into the `with` manager's storage"
    elif shown is None:
        verb = (f"cannot store a copy of {tname} here" if copied
                else f"cannot move a {tname} here")
    else:
        verb = (f"cannot store a copy of {tname} in '{shown}' here"
                if copied else f"cannot move a {tname} into '{shown}' here")
    leaf = storage_move_leaf_reason(moved)
    head = (f"{verb}: {where}, {tname} is not movable"
            if where is not None else f"{verb}: {tname} is not movable")
    if leaf == "marked @nomove":
        head += " (marked @nomove)"
    why, hint = _HINTS.get((req.route, statement), _HINTS[req.route])
    n = shown if shown is not None else "it"
    q = f"'{shown}'" if shown is not None else "the value"
    v = str(held.inner) if isinstance(held, OptionalType) else tname
    hint = hint.format(n=n, q=q, t=tname, s=statement, v=v)
    if hint and req.checked \
            and req.route is not WriteRoute.ERROR_RETURN:
        # The checked result moves wherever it lands: the escape also
        # needs a call that builds the value in place.
        hint += ", from a call without @error_return"
    why = "  " + why.format(n=n, q=q, t=tname, s=statement, v=v)
    lines = [head, why + ";", "  " + hint] if hint else [head, why]
    if leaf != "marked @nomove":
        chain = build_chain(
            moved, tname,
            lambda x: storage_move(x) is not MoveVerdict.NOT_MOVABLE,
            storage_move_parts, storage_move_leaf_reason)
        if chain is not None:
            lines.append(render_chain(chain, "movable"))
    return "\n".join(lines)


def display_name(name: str) -> 'str | None':
    """A written name as a diagnostic shows it; None for storage the
    compiler made up (`__await_lift_0`) or none at all."""
    if not name or name.startswith("__"):
        return None
    return name


def stamp_write(lc: '_LowerCtx', dest: WriteDest, held_t: TpyType, *,
                name: str, loc: 'SourceLocation | None',
                source: WriteSource = WriteSource.PRVALUE,
                route: 'WriteRoute | None' = None, braced: bool = False,
                copied: bool = False, first: bool = False,
                same_type: bool = True,
                binding_t: 'TpyType | None' = None,
                statement: str = "statement",
                src: object = None, walrus: bool = False,
                value_only: bool = False,
                checked: bool = False) -> WriteStamp:
    """`decide_write` at a lowering site: the binding form's route comes
    from where the write sits (a frame, an Optional or union local, the
    innermost compound statement), and an open obligation is kept on the
    lowered body for the per-instantiation check. `binding_t` is the
    local's declared type where it differs from what the slot holds (a
    `P | None` local re-pointed at a `P`); `src` the value's source
    expression, a `copy(x)` of which is a copy landed in the slot;
    `walrus`, a `:=` target, declared ahead of the statement holding it;
    `value_only`, as `stamp`'s."""
    if src is not None and copy_call_arg(src, lc.analyzer) is not None:
        copied = True
    if route is None:
        route, statement = write_route(
            lc, binding_t if binding_t is not None else held_t, name,
            walrus=walrus)
    if (lc.top_level_scope or lc.module_init_body) \
            and (route, "module") in _HINTS:
        statement = "module"
    return stamp(WriteReq(
        dest=dest, held_t=held_t, source=source, name=name, loc=loc,
        route=route, braced=braced, same_type=same_type, copied=copied,
        statement=statement, first=first, checked=checked), lc.func,
        value_only=value_only)


def global_first_fill(lc: '_LowerCtx', held_t: TpyType, slot_t: TpyType, *,
                      name: str, loc: 'SourceLocation | None',
                      source: WriteSource, braced: bool) -> WriteFill:
    """A module global's straight-line first value landing in its hoisted
    slot: decided as the static slot's first value (a value of the
    declared type is never refused), written through the helper into the
    empty slot."""
    fill = stamp_write(lc, WriteDest.GLOBAL_SLOT, held_t, name=name, loc=loc,
                       source=source, first=True,
                       same_type=held_t == slot_t).fill
    if fill is WriteFill.DIRECT:
        return WriteFill.ASSIGN if braced else WriteFill.WRITE
    return fill


def stamp(req: WriteReq, func: 'TpyFunction', *,
          value_only: bool = False) -> WriteStamp:
    """`decide_write`, its open obligation kept on `func`'s lowered body
    for the per-instantiation check: every slot write's one entry.
    `value_only`: the slot holds a value only where the instantiation
    binds a value type (`val_or_ptr_t<T>`), a pointer otherwise."""
    decision = decide_write(req)
    if decision.obligation is not None:
        ob = decision.obligation
        if value_only:
            ob = replace(ob, value_only=True)
        _record_open(func, ob)
    return decision.stamp


def stamp_open_result(lc: '_LowerCtx', open_t: TpyType,
                      value_t: 'TpyType | None', *, name: str,
                      loc: 'SourceLocation | None', lent: bool) -> None:
    """An open-result local's write (`reseat_result<T>`): a named place
    (`lent`) is re-pointed at or copied, never moved; a value of a
    declared `Own[T]` moves into the slot (`decide_write`); a bare `T`
    result moves only at an instantiation binding it to `Own[X]`, which
    the per-instantiation check answers."""
    if lent:
        return
    owned = isinstance(unwrap_readonly(unwrap_ref_type(value_t)), OwnType) \
        if isinstance(value_t, TpyType) else False
    if owned:
        stamp_write(lc, WriteDest.OWN_SLOT, open_t, name=name, loc=loc)
        return
    route, statement = write_route(lc, open_t, name)
    _record_open(lc.func, OpenSlotMove(open_t, name, loc, route, statement,
                                       owned_only=True))


def moved_type(lc: '_LowerCtx | None', source: object,
              fallback: TpyType) -> TpyType:
    """The type a write's value has before any conversion into its slot
    (a `Q` landing in a `Q | P` local, a `D` upcast into a `Base` slot):
    what moves. `fallback` where the source expression has no type."""
    t = (lc.analyzer.get_expr_type(source)
         if source is not None and lc is not None else None)
    if not isinstance(t, TpyType):
        return fallback
    return unwrap_readonly(unwrap_own(unwrap_ref_type(unwrap_send_sync(t))))


def borrow_tuple_held(t: TpyType) -> TpyType:
    """What a tuple in its borrow / result form (`std::tuple<P*, int32_t>`)
    holds: an element lent as a pointer is a `Ptr`, which moves nothing,
    so only the tuple's own value elements move with it."""
    bare = unwrap_readonly(unwrap_ref_type(t))
    if not isinstance(bare, TupleType):
        return t
    return TupleType(tuple(
        PtrType(e) if TupleType._element_is_pointer_repr(e)
        else borrow_tuple_held(e) for e in bare.element_types))


def _record_open(func: 'TpyFunction',
                 obligation: 'OpenSlotMove | OpenPlaceholder') -> None:
    lowered = _lowering_module()
    if lowered is not None:
        lowered.open_obligations.append((func, obligation))


def _lowering_module() -> 'LoweredModule | None':
    compiler = get_current_compiler()
    return compiler.lowering_module if compiler is not None else None


class PlaceholderPos(Enum):
    """Where a slot is declared ahead of its first value, as the warning
    names it."""
    HOIST = auto()          # ahead of an if / try / loop / with / match
    WALRUS = auto()         # ahead of the statement holding the `:=`
    DECL = auto()           # an annotation without a value


@dataclass(frozen=True)
class PlaceholderRun:
    """A placeholder whose default construction runs an `__init__` with
    effects (`init_has_effects`): the warning of the extra run."""
    name: str
    record: str
    loc: 'SourceLocation | None'
    pos: PlaceholderPos
    statement: str = "statement"


@dataclass(frozen=True)
class OpenPlaceholder:
    """A generic body's placeholder whose `init_has_effects` an
    instantiation decides."""
    held_t: TpyType
    name: str
    loc: 'SourceLocation | None'
    pos: PlaceholderPos
    statement: str = "statement"


def placeholder_warning(run: 'PlaceholderRun', *,
                        where: str | None = None) -> str:
    """The warning of a placeholder's extra `__init__` run; `where` names a
    generic instantiation."""
    if run.pos is PlaceholderPos.DECL:
        at = "where it is declared"
    elif run.pos is PlaceholderPos.WALRUS:
        at = "before the statement holding its `:=`"
    else:
        at = f"before the {run.statement}"
    text = (f"'{run.name}' is created empty {at}, which runs "
            f"`{run.record}.__init__()` once more than CPython; "
            f"give it a value first, or keep work out of `__init__`")
    return text if where is None else f"{text}; {where}"


def note_placeholder(lc: '_LowerCtx', name: str, t: 'TpyType | None',
                     loc: 'SourceLocation | None',
                     pos: PlaceholderPos,
                     statement: str | None = None) -> None:
    """Record a slot declared ahead of its first value whose default
    construction runs an `__init__` with effects (or may, at an open
    type): the one producer of the placeholder warning."""
    if not isinstance(t, TpyType):
        return
    lowered = _lowering_module()
    if lowered is None:
        return
    effects, rec = init_has_effects(t)
    if effects is InitEffects.NO:
        return
    if statement is None:
        statement = (_hoist_statement(lc) if pos is PlaceholderPos.HOIST
                     else "statement")
    if loc is None:
        loc = getattr(lc.func, "loc", None)
    if effects is InitEffects.MAYBE:
        _record_open(lc.func, OpenPlaceholder(t, name, loc, pos, statement))
        return
    assert rec is not None
    run = PlaceholderRun(name, rec.name, loc, pos, statement)
    if run not in lowered.placeholder_runs:
        lowered.placeholder_runs.append(run)


def placeholder(lc: '_LowerCtx', name: str, t: 'TpyType | None',
                loc: 'SourceLocation | None',
                pos: PlaceholderPos = PlaceholderPos.HOIST,
                statement: str | None = None) -> str:
    """The declarator suffix of a slot of type `t` declared ahead of its
    first value (`placeholder_suffix`), its run recorded
    (`note_placeholder`)."""
    note_placeholder(lc, name, t, loc, pos, statement)
    return placeholder_suffix(t)


def borrow_tuple_placeholder(lc: '_LowerCtx', name: str, t: TpyType,
                             loc: 'SourceLocation | None',
                             pos: PlaceholderPos = PlaceholderPos.HOIST,
                             statement: str | None = None) -> str:
    """`placeholder` of a borrow-form tuple (`std::tuple<int32_t, P*>`):
    its reference elements are pointers, so only its value elements are
    built ahead of the first value."""
    for elem in getattr(t, "element_types", ()):
        if isinstance(elem, TpyType) and elem.is_value_type():
            note_placeholder(lc, name, elem, loc, pos, statement)
    return placeholder_suffix(t)


def _hoist_statement(lc: '_LowerCtx') -> str:
    return (statement_word(lc.compound_decls[-1].stmt) if lc.compound_decls
            else "statement")


_STATEMENT_NAMES = ((TpyIf, "if"), (TpyWhile, "loop"), (TpyForEach, "loop"),
                    (TpyTry, "try"),
                    (TpyWith, "with"), (TpyMatch, "match"))


def write_route(lc: '_LowerCtx', held_t: TpyType, name: str, *,
                walrus: bool = False) -> tuple[WriteRoute, str]:
    """The binding form a write of `name` at the current lowering position
    takes: a name the innermost compound statement it sits in declares
    ahead of itself is a hoist -- a walrus's ahead of the statement holding
    it, whichever arm binds; any other write rebinds."""
    held = unwrap_readonly(held_t)
    if lc.frame is not None:
        return WriteRoute.FRAME, frame_word(lc.frame.shape)
    if isinstance(held, OptionalType) or union_or_wrapper_alternatives(held):
        return WriteRoute.OPTIONAL, "statement"
    entry = lc.compound_decls[-1] if lc.compound_decls else None
    # Declared ahead of the statement: bound after it began, in the scope
    # around it (a name first bound inside one arm stays that arm's).
    if entry is not None and name not in entry.before and (
            walrus or name in entry.declared):
        word = statement_word(entry.stmt)
        if word == "if" and not walrus:
            return WriteRoute.HOIST_BRANCHES, word
        return WriteRoute.HOIST_STATEMENT, word
    if walrus and not lc.compound_decls:
        return WriteRoute.HOIST_STATEMENT, "statement"
    return WriteRoute.REBIND, "statement"


def frame_word(shape: ResumableShape) -> str:
    """A resumable frame's function, as the diagnostics name it."""
    return ("async function" if shape is ResumableShape.ASYNC
            else "generator")


def statement_word(stmt: object) -> str:
    """The compound statement a slot is declared ahead of, as the
    diagnostics name it."""
    for cls, word in _STATEMENT_NAMES:
        if isinstance(stmt, cls):
            return word
    return "statement"


def lent_unless_value(t: 'TpyType | None') -> bool:
    """Whether a result of type `t` takes its form per instantiation (the
    async payload's trait form: a bare open `T`, a generic `T | None`): a
    value at an instantiation binding a value type, lent at a reference
    type -- so it moves only where `T` binds a value type."""
    return isinstance(t, TpyType) and classify_result_representation(
        t, position=ResultPosition.ASYNC_PAYLOAD) \
        is ResultRepresentation.ASYNC_TRAIT


def enter_source(enter_t: 'TpyType | None') -> WriteSource:
    """What a `with` item's `__enter__()` result is to its target: built
    for it when returned by value, lent when returned by reference."""
    return (WriteSource.BORROW if returns_cpp_reference_shape(enter_t)
            else WriteSource.PRVALUE)


def write_braced(value: THIRExpr) -> bool:
    """Whether a lowered value renders as a bare brace (`{1, 2}`), which
    only an assignment of the declared type deduces."""
    return (isinstance(value, THIRContainerLiteral)
            and value.renders_bare_brace)


# What a lent write site may move: a value no name refers to after the
# statement -- built, copied, converted or computed for the slot.
_CERTAIN_MOVES = (
    THIRCtorCall, THIRCopy, THIRRecordCopy, THIRBinOp, THIRUnaryArith,
    THIRTupleLiteral, THIRContainerLiteral, THIRLiteral, THIRStrLiteral,
    THIRBytesLiteral, THIRCharLiteral, THIRArrayComprehension,
    THIRComprehensionBlock, THIRDefaultConstruct, THIRListRepeat,
    THIRFormConvert, THIRUnionConvert, THIRDecayCopy, THIROwnOptRebuild,
    THIRErrorReturnUnwrap)


def write_source(value: THIRExpr, *, lent: bool = False) -> WriteSource:
    """What a slot write's lowered value is to the decider: a value built
    for the slot, or moved out of its place, which relocates it either way;
    with `lent`, a value the write copies (a destination that copies one,
    a frame's `frame_slot`) unless it is certainly a move."""
    if isinstance(value, THIRMove):
        return WriteSource.RELOCATED
    if not lent:
        return WriteSource.PRVALUE
    # Only a spelling that certainly moves is a move; any other is copied,
    # since refusing a copy of a place would reject master programs. The
    # silent moves this misses (a member of a temporary, a by-value user
    # `__getitem__`) wait for the C++ value-category fact:
    # BUGS.md#nomove-member-of-temporary-moves.
    return (WriteSource.PRVALUE if _certain_move(value)
            else WriteSource.BORROW)


def _certain_move(value: THIRExpr) -> bool:
    if isinstance(value, THIRCoerce):
        # A coercion handing back its operand's storage is a copy of that
        # place; one making a value of its own is a move.
        rule = coercion_rule(value.coercion_name)
        storage = (rule.operand_storage if rule is not None
                   else OperandStorage.UNKNOWN)
        if storage is OperandStorage.READS:
            return False
        if storage is not OperandStorage.UNKNOWN:
            return True
        return _certain_move(value.expr)
    if isinstance(value, THIRIfExpr):
        return _certain_move(value.then) or _certain_move(value.orelse)
    if isinstance(value, THIRValueSelect):
        return (value.lhs_move or value.lhs_cast is not None
                or value.rhs_cast is not None
                or _certain_move(value.lhs) or _certain_move(value.rhs))
    if isinstance(value, (THIRCall, THIRMethodCall)):
        return value.source is None or value.source.prvalue
    return isinstance(value, (THIRMove,) + _CERTAIN_MOVES)


def check_open_obligations(compiler: object, groups: list) -> list:
    """The per-instantiation verdicts of every generic body's open slot
    moves and placeholders (`OpenSlotMove`, `OpenPlaceholder`), at each
    instantiation the copy walk formed from concrete code
    (`OwnCopyVerdicts.bodies`): a slot move whose value is not movable
    at an instantiation is refused at the body's line, naming the
    instantiating call, as the body written at that type is; a placeholder
    whose default construction runs an `__init__` with effects warns.
    `groups` holds (function, its compiled module, its obligations);
    returns (compiled module, warning) pairs, raises a refusal."""
    by_body = {id(func): (compiled, obligations)
               for func, compiled, obligations in groups}
    by_name = {m.analyzer.ctx.module_name: m
               for m in compiler.modules.values() if m.analyzer is not None}
    warnings: list = []
    seen_warnings: set = set()
    for fi, types, extents, root in compiler.own_copy_verdicts.bodies:
        entry = by_body.get(id(getattr(fi, "body", None)))
        if entry is None:
            continue
        compiled, obligations = entry
        module = (by_name.get(root.site[0])
                  if root is not None and root.site else None)
        analyzer = (module.analyzer if module is not None
                    and module.analyzer is not None else compiled.analyzer)
        subst = {**types, **extents}
        where = _instantiation_text(
            fi, subst, root.loc if root is not None else None, module,
            analyzer)
        for ob in obligations:
            held = _substituted(analyzer.type_ops, ob.held_t, subst)
            if isinstance(ob, OpenSlotMove):
                if ob.owned_only and not isinstance(unwrap_readonly(held),
                                                    OwnType):
                    continue
                if ob.value_only and not unwrap_readonly(held).is_value_type():
                    continue
                held = unwrap_own(unwrap_readonly(held))
                if storage_move(_moved(unwrap_readonly(held),
                                       ob.borrow_tuple)) \
                        is MoveVerdict.NOT_MOVABLE:
                    shown = replace(ob, held_t=held)
                    err = SlotWriteRefused(
                        refusal_text(shown, where=where), ob.loc)
                    if (compiled.path is not None
                            and not compiled.is_entry_point):
                        err.filename = os.path.relpath(compiled.path)
                    raise err
                continue
            effects, rec = init_has_effects(held)
            if effects is not InitEffects.YES or rec is None:
                continue
            run = PlaceholderRun(ob.name, rec.name, ob.loc, ob.pos,
                                 ob.statement)
            text = placeholder_warning(run, where=where)
            key = (id(compiled), text, getattr(ob.loc, "line", None))
            if key in seen_warnings:
                continue
            seen_warnings.add(key)
            warnings.append((compiled, Diagnostic(
                DiagnosticLevel.WARNING, text, ob.loc)))
    return warnings


def _substituted(type_ops: 'TypeOperations', t: TpyType, subst: dict) -> TpyType:
    """`t` at an instantiation, its integer arguments included; a type
    parameter the instantiation does not bind (a method's own, which its
    call edges bind) stays open."""
    try:
        return type_ops.substitute_type_params(t, subst)
    except SemanticError:
        return type_ops.substitute_types(
            t, {n: v for n, v in subst.items() if isinstance(v, TpyType)})


def _instantiation_text(fi: object, subst: dict,
                        call_loc: 'SourceLocation | None',
                        module: object, analyzer: object) -> str:
    """`at choose[P] (called at main.py:19)`: the arguments in the order
    the class's, then the function's, type parameters are declared."""
    owner = getattr(fi, "owning_type_qname", None)
    name = getattr(fi, "name", "?")
    order: list[str] = []
    if owner:
        name = f"{owner.rsplit('.', 1)[-1]}.{name}"
        rec = analyzer.registry.find_record_by_qname(owner)
        order += list(getattr(rec, "type_params", None) or ())
    order += list(getattr(fi, "type_params", None) or ())
    keys = sorted(subst, key=lambda k: order.index(k) if k in order
                  else len(order))
    args = ", ".join(str(subst[k]) for k in keys)
    text = f"at `{name}[{args}]`"
    line = getattr(call_loc, "line", None)
    if line is not None:
        path = getattr(module, "path", None)
        file = os.path.basename(str(path)) if path is not None else "?"
        text += f" (called at {file}:{line})"
    return text
