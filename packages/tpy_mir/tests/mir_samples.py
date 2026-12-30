"""Programs with their numbers and what the analysis answers about them, written
by hand, and the text of both."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from thir_samples import (
    AREA, CLASSES, LIBRARY, LIBRARY_CLASSES, LIST_APPEND, LIST_ITER, LIST_NEW, LOOPS, NEXT,
    P_INIT, PICK, PROTOCOLS, R, R_INIT, REBIND, RENAME, RENAMED, SHOW, SHOW_RENAME, STR, USE, call,
    main, num, read, text, through,
)

from tpy_mir import (
    NO_EFFECTS, BodyId, Counter, Holds, Keep, MirResult, Saves, Slot, Storage, Summary,
)
from tpy_thir import (
    Change, ClassType, Effects, ExprStmt, Failure, FuncId, FunctionDecl, If,
    Logic, LogicOp, Module, ParamDecl, Path, Program, Read, Ref, number,
)

# What the text of a program with its results is made of.
Sample = tuple[Program, dict[FuncId, MirResult], dict[FuncId, Summary]]


def program(*functions: FunctionDecl, modules: tuple[str, ...] = ("main",)) -> Program:
    """These functions, with the classes and protocols of their modules."""
    used = {f.id.owner for f in functions}
    return Program(
        tuple(map(Module, modules)), functions,
        tuple(c for c in (*LIBRARY_CLASSES, *CLASSES) if c.id.name in used),
        tuple(p for p in PROTOCOLS if p.id.name in used), (), "main")


def numbered(f: FunctionDecl, *lines: int) -> FunctionDecl:
    """`lines`: of the nodes, by their numbers."""
    each = iter(lines)
    return number(f, lambda _: next(each, None))


def declared(f: FunctionDecl) -> FunctionDecl:
    return replace(f, body=None)


def sample(program: Program, found: dict[FuncId, tuple[Summary, MirResult]]) -> Sample:
    return (program, {id: r for id, (_, r) in found.items()},
            {id: s for id, (s, _) in found.items()})


def answers(summary: Summary = Summary(), leading: tuple[int, ...] | None = None,
            **tables: dict[Any, Any]) -> tuple[Summary, MirResult]:
    out = MirResult(leading=leading)
    for name, rows in tables.items():
        for key, answer in rows.items():
            getattr(out, name).put(key, answer)
    return summary, out


ANY, CHECK = frozenset({Failure.ANY}), frozenset({Failure.CHECK})
OWN_NAME, NAME = Path(0, ("name",)), Path(1)


def replaces(*lines: int, **more: Any) -> Summary:
    """`r.name` is replaced, on these lines."""
    change = OWN_NAME, Change.REPLACES
    return Summary(replace(NO_EFFECTS, writes=frozenset({change}), **more),
                   frozenset((*change, line) for line in lines))


# numbers and a check
NUMBERS = sample(program(numbered(AREA)), {AREA.id: answers(
    Summary(replace(NO_EFFECTS, fails=CHECK)),
    saves={2: Saves(), 5: Saves(), 11: Saves()}, fails={8: CHECK, 10: CHECK})})

# a text that something changes while it is in use
_NAME = Read(through("r", "name"))
_RENAME = call(RENAME.id, read("r"))
G = replace(
    main(If(Logic(LogicOp.AND, read("ready"), call(PICK.id, _NAME, _RENAME)),
            (ExprStmt(call(SHOW.id, text("one"), num(1))),),
            (If(call(PICK.id, _NAME, _RENAME),
                (ExprStmt(call(SHOW.id, text("two"), num(2))),)),)),
         params=(("r", Ref(ClassType(R))), ("ready", STR))),
    id=FuncId("main", None, "g"),
    params=(ParamDecl("r", Ref(ClassType(R))), ParamDecl("ready", PICK.result)))
_ANYTHING: dict[str, Any] = {"known": False, "reads": frozenset({OWN_NAME}), "fails": ANY}
CHANGED_TEXT = sample(program(
    numbered(R_INIT), SHOW, numbered(RENAME, 4, 4, 4, 5, 5),
    numbered(RENAMED, 8, 8, 8, 9, 9, 9, 9), declared(PICK), numbered(SHOW_RENAME), numbered(G),
), {
    R_INIT.id: answers(replaces(reads=frozenset({NAME})), leading=(2,)),
    RENAME.id: answers(replaces(4), saves={2: Saves(), 4: Saves()}),
    RENAMED.id: answers(replaces(8, known=False, reads=frozenset({NAME}), fails=ANY),
                        saves={2: Saves(), 6: Saves()}),
    SHOW_RENAME.id: answers(replaces(4, 8, **_ANYTHING), saves={
        5: Saves(((1, Keep.OWN),)), 10: Saves(((8, Keep.OWN),))}),
    G.id: answers(replaces(4, **_ANYTHING), saves={
        5: Saves(((2, Keep.OWN),)), 6: Saves(), 11: Saves(), 16: Saves(((13, Keep.OWN),)),
        21: Saves()}),
})

# the loops
LOOP = sample(program(
    *(f for f in LIBRARY if f.id in (LIST_NEW, LIST_APPEND, LIST_ITER, NEXT)), declared(USE),
    numbered(LOOPS), modules=("typing", "builtins", "main"),
), {LOOPS.id: answers(
    Summary(Effects(output=True, fails=ANY | CHECK)),
    slots={"names": Slot(BodyId(), 0, 1, starts=True), "out": Slot(BodyId(), 1, 3, starts=True),
           "n": Slot(BodyId(5), 0, 5), "i": Slot(BodyId(16), 0, 16)},
    fills={1: "names", 3: "out"}, holds={1: Holds.EMPTY, 3: Holds.EMPTY},
    drops={BodyId(): ("out", "names")}, storage={"n": Storage.VIEW}, counter={16: Counter.SAME})})

# one name, several objects
REBOUND = sample(program(declared(P_INIT), numbered(REBIND)), {REBIND.id: answers(
    Summary(replace(NO_EFFECTS, fails=ANY)),
    slots={n: Slot(BodyId(), k, at, starts=True)
           for k, (n, at) in enumerate((("_o1", 2), ("q", 4), ("r", 6), ("_o2", 9)))},
    fills={2: "_o1", 9: "_o2"}, means={3: "_o1", 10: "_o2", 13: "_o1"},
    holds={2: Holds.EMPTY, 9: Holds.EMPTY}, drops={BodyId(): ("_o2", "_o1")}, saves={2: Saves()})})

SAMPLES: dict[str, Sample] = {
    "numbers": NUMBERS, "changed text": CHANGED_TEXT, "loops": LOOP, "rebind": REBOUND}
