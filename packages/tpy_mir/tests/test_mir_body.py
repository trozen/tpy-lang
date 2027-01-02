"""The text of a body in blocks: every statement and every end of a block."""

from __future__ import annotations

from dataclasses import replace
from random import Random

from counting import work
from mir_samples import NUMBERS
from one_change import Values, same_text

from tpy_mir import (
    BasicBlock, Branch, Catch, Drop, Fail, Goto, Invoke, MirBody, Return, Suspend, Switch,
    SwitchClass, to_text,
)
from tpy_thir import (
    Bool, Call, Check, ClassDecl, ClassId, ClassType, Clear, Copy, Fixed, FixedInt, FuncId,
    FunctionDecl, Literal, Local, LocalDecl, LocalKind, Module, NativeClass, Op, Operation,
    ParamDecl, Program, Read, Store, Unit,
)

I32 = FixedInt(32)
ERROR = ClassType(ClassId("main", "Oops"))


def read(name: str, number: int | None = None) -> Read:
    return Read(Local(name), number=number)


def test_numbers() -> None:
    program = NUMBERS[0]
    area = program.functions[0].id
    overflow = frozenset({Check.OVERFLOW})
    body = MirBody(area, tuple(LocalDecl(n, t, LocalKind.HIDDEN) for n, t in (
        ("_t2", Bool()), ("_t8", I32), ("_t10", I32), ("_e", I32))), (
        BasicBlock((Store(Local("_t2"), Op(Operation.LT, (read("w", 0), Literal(0, I32, number=1)),
                                           frozenset(), Bool(), number=2)),),
                   Branch(read("_t2"), 1, 2, number=3)),
        BasicBlock((), Return(Literal(0, I32, number=4), number=5)),
        BasicBlock((), Invoke(Local("_t8"), Op(
            Operation.MUL, (read("w", 6), read("h", 7)), overflow, I32, number=8),
                              3, thrown=Catch(Local("_e"), 5))),
        BasicBlock((), Invoke(Local("_t10"), Op(
            Operation.ADD, (read("_t8"), Literal(1, I32, number=9)), overflow, I32, number=10),
                              4, thrown=Catch(Local("_e"), 5))),
        BasicBlock((), Return(read("_t10"), number=11)),
        BasicBlock((), Fail(Local("_e"))),
    ))
    assert to_text(program, body) == """\
body area
  locals _t2: bool, _t8: i32, _t10: i32, _e: i32
  bb0:
    _t2 = #2 lt(#0 read w, #1 0:i32):bool
    #3 branch read _t2 ? bb1 : bb2
  bb1:
    #5 return #4 0:i32
  bb2:
    invoke _t8 = #8 mul[overflow](#6 read w, #7 read h):i32, ok -> bb3, thrown _e -> bb5
  bb3:
    invoke _t10 = #10 add[overflow](read _t8, #9 1:i32):i32, ok -> bb4, thrown _e -> bb5
  bb4:
    #11 return read _t10
  bb5:
    fail _e
"""


def other_ends() -> tuple[Program, MirBody]:
    g = FunctionDecl(FuncId("main", None, "g"), (ParamDecl("x", I32),), Unit(), None,
                     may_interrupt=False)
    program = Program((Module("main"),), (g,), (ClassDecl(ERROR.id, (), NativeClass()),), (), (),
                      "main")
    body = MirBody(program.functions[0].id, (), (
        BasicBlock((Drop(Local("p"), number=7), Clear(Local("x"))), Goto(1)),
        BasicBlock((), Switch(read("x"), ((1, 2), ("RED", 3)), 4)),
        BasicBlock((), SwitchClass(Local("_e"), ((ERROR, 3),), 4)),
        BasicBlock((), Suspend(read("x"), 4, 0)),
        BasicBlock((), Return()),
        BasicBlock((), Invoke(None, Call(Fixed(program.functions[0].id), (), (read("x"),),
                                           Unit()), 4, returned=Catch(Local("_r"), 0),
                              thrown=Catch(Local("_e"), 1))),
        BasicBlock((), Invoke(Local("_c"), Copy(read("x")), 4, thrown=Catch(Local("_e"), 1))),
        BasicBlock((), Switch(read("x"), ((-1, 2),))),
    ))
    return program, body


def test_the_other_ends() -> None:
    program, body = other_ends()
    assert to_text(program, body) == """\
body g
  bb0:
    #7 drop p
    clear x
    goto bb1
  bb1:
    switch read x: 1 -> bb2, .RED -> bb3, default -> bb4
  bb2:
    switch class _e: Oops -> bb3, default -> bb4
  bb3:
    suspend read x, resumed -> bb4, abandoned -> bb0
  bb4:
    return
  bb5:
    invoke call g(read x), ok -> bb4, returned _r -> bb0, thrown _e -> bb1
  bb6:
    invoke _c = copy read x, ok -> bb4, thrown _e -> bb1
  bb7:
    switch read x: -1 -> bb2
"""


def test_every_part_is_said() -> None:
    """Another value anywhere in a body gives another text."""
    program, body = other_ends()
    changes = [
        replace(body, locals=(LocalDecl("a", I32),)),
        replace(body, locals=(LocalDecl("a", I32, LocalKind.HIDDEN),)),
        replace(body, locals=(LocalDecl("b", Bool()),)),
        *(replace(body, blocks=(*body.blocks, BasicBlock((Drop(Local(n), number=k),), end)))
          for n, k, end in (
              ("p", None, Goto(2)), ("q", 8, Fail(Local("_r"))),
              ("p", 7, Branch(read("x"), 2, 3)),
              ("p", 7, Branch(read("y"), 3, 2)), ("p", 7, Return(read("x"))),
              ("p", 7, Return(read("x"), number=3)),
              ("p", 7, Fail(Local("_e"))),
              ("p", 7, Suspend(read("x"), 4, 0, number=9)), ("p", 7, Goto(2, number=9)),
              ("p", 7, Suspend(read("y"), 5, 1)),
              ("p", 7, Switch(read("y"), (("1", 2),))), ("p", 7, Switch(read("x"), ((1, 2),))),
              ("p", 7, SwitchClass(Local("_r"), (), None)),
              ("p", 7, Invoke(Local("_d"), Copy(read("y")), 3)))),
    ]
    r = Random(0)
    values = Values([body, *changes])
    for holder, there in values.parts.items():
        of_mir = holder[0].__module__.startswith("tpy_mir") or holder[0] is LocalDecl
        if not of_mir or holder[1] in ("", "function"):
            continue  # the tests of THIR change the rest
        if holder[1] == "number" and all(p.value is None for p in there):
            continue  # one kind of end shows it for all
        changed, bad = same_text(there, values, r, lambda b: to_text(program, b))
        assert changed and not bad, holder


def test_work_grows_with_the_size() -> None:
    small, large = (work(lambda p=straight(n): to_text(*p)) for n in (100, 200))
    assert 0 < large < 2.5 * small


def straight(n: int) -> tuple[Program, MirBody]:
    program = NUMBERS[0]
    names = [f"x{k}" for k in range(n)]
    return program, MirBody(program.functions[0].id, tuple(LocalDecl(x, I32) for x in names), (
        BasicBlock(tuple(Store(Local(x), Literal(1, I32)) for x in names), Return()),))


def test_the_bodies_of_all_functions_take_work_that_grows_with_their_number() -> None:
    def all_bodies(n: int) -> None:
        program = Program((Module("main"),), tuple(
            FunctionDecl(FuncId("main", None, f"f{k}"), (), Unit(), None,
                         may_interrupt=False) for k in range(n)),
            (), (), (), "main")
        for f in program.functions:
            to_text(program, MirBody(f.id, (), (BasicBlock((), Return()),)))

    small, large = (work(lambda n=n: all_bodies(n)) for n in (100, 200))
    assert 0 < large < 2.5 * small
