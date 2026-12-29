"""What the analysis answers: what a call does, which operands run first, where a
variable lives, and what is not answered."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from analyze_samples import (
    ANY, FAILS, G, GET, H, HIDES, PURE, RAISES_A, RAISES_B, SAY, SET, STORE_LINE, add, analyzed,
    both, effects, f, less, of, two,
)
from thir_samples import BOOL, I32, UNIT, call, func, num, op, read
from tpy_analyze import NotAnalyzed, analyze
from tpy_mir import (
    SIGNS, BodyId, BodyPart, Counter, Gaps, Gathered, Keep, MirResult, Slot, type_name,
)
from tpy_mir.model.gaps import WORDS
from tpy_thir import (
    AnyPath, BigInt, Binding, BindingKind, Block, Borrowed, Bytes, Break, Change, Char, ClassDecl,
    ClassId, ClassType, Clear, Continue, Convert, Count, Effects, ExprStmt, Failure, Field,
    FieldDecl, FixedInt, Float, ForEach, FuncId, FunctionDecl, Global, GlobalDecl, If, Literal,
    Local, LocalDecl, LocalKind, Logic, LogicOp, Module, NativeFunction, Operation, ParamDecl,
    Path, Place, Program, Read, Ref, Return, Stmt, Store, Str, Type, TypeVar, Value, While, check,
    number, to_text, walk,
)


DIVIDES = op("floordiv", read("n"), num(2), checks=("zero_division",))
NARROWS = Convert(Literal(1, FixedInt(64)), I32, True)
# A float as a whole number.
WHOLE = Convert(Literal(2.5, Float(64)), I32, True)


def result(fn: FunctionDecl, *more: FunctionDecl) -> tuple[Program, Any, MirResult]:
    program, found = analyzed(*more, fn)
    [numbered] = [g for g in program.functions if g.id == fn.id]
    return program, numbered, found.results[fn.id]


def first(v: Value, gives: Type = I32) -> list[str]:
    """The operands of `return v` that run before the rest."""
    program, fn, r = result(f(Return(v), result=gives))
    texts = {n.number: to_text(n, program, fn).split(" ", 1)[1] for n in walk(fn.statements)
             if isinstance(n, Value)}
    saves = r.saves[fn.statements[0].number]
    assert all(keep is Keep.VALUE for _, keep in saves.operands)
    return [texts[n] for n, _ in saves.operands]


# --------------------------------------------------------- what a call does

def does(fn: FunctionDecl, *more: FunctionDecl) -> Effects:
    return result(fn, *more)[2].summary.effects


def test_a_function_does_what_it_calls() -> None:
    assert does(f(Return(of(SAY)))) == effects(output=True)
    assert does(f(Return(of(SET)))) == effects(
        writes=frozenset({(Path(G), Change.REPLACES)}))
    assert does(f(Return(add(of(GET), num(1))))) == effects(
        reads=frozenset({Path(G)}), fails=frozenset({Failure.CHECK}))
    assert does(f(Return(of(ANY)))) == Effects()


def test_its_own_variables_are_no_effect() -> None:
    assert does(f(Store(Local("x"), read("n")), Return(read("x")), x=I32)) == effects()


def test_functions_that_call_each_other_do_what_all_do() -> None:
    ping = func("ping", ("n", I32), result=I32)
    pong = func("pong", ("n", I32), result=I32,
                body=(ExprStmt(of(SAY)), Return(of(ping))))
    ping = func("ping", ("n", I32), result=I32,
                body=(ExprStmt(of(SET)), Return(of(pong))))
    all_of = effects(writes=frozenset({(Path(G), Change.REPLACES)}), output=True)
    for order in ((ping, pong), (pong, ping)):
        found = analyzed(*order)[1].results
        assert [found[x.id].summary.effects for x in order] == [all_of, all_of]


def test_the_lines_of_writes_are_its_own_stores() -> None:
    assert result(f(Store(G, num(1)), Return(of(SET))))[2].summary.lines == {
        (Path(G), Change.REPLACES, STORE_LINE)}
    assert result(f(Return(of(SET))))[2].summary.lines == frozenset()


# --------------------------------------------------- what runs before the rest

@pytest.mark.parametrize("a, b, runs_first", [
    (of(SAY, 1), of(SAY, 2), True),            # the output would be another one
    (of(SAY, 1), of(PURE, 2), False),
    (of(PURE, 1), of(PURE, 2), False),
    (Read(G), of(SET), True),                  # the read would see what is written
    (Read(H), of(SET), False),
    (of(SET), Read(G), True),
    (of(SET), of(SET, 2), True),
    (Read(G), Read(G), False),
    (Read(G), of(GET), False),
    (Read(H), of(ANY), True),                  # may write any variable of a module
    (read("n"), of(ANY), False),               # but none of the function
    (num(1), of(ANY), False),
    (of(ANY), of(SAY), True),
    (add(read("n"), num(1)), of(SAY), True),   # after a failed check nothing is written
    (of(SAY), add(read("n"), num(1)), True),
    (add(read("n"), num(1)), of(PURE), False),
    (add(read("n"), num(1)), add(read("n"), num(2)), False),   # which check fails: open
    (DIVIDES, add(read("n"), num(1)), True),   # but not of two classes of error
    (add(read("n"), num(1)), DIVIDES, True),
    (NARROWS, NARROWS, False),
    # Not a number is another error than too large a one.
    (WHOLE, WHOLE, True),
    (NARROWS, WHOLE, True),
    (add(read("n"), num(1)), of(FAILS), True),                 # nor an error of others
    (of(FAILS), of(FAILS), True),
    (of(RAISES_A), of(RAISES_B), True),        # which of two errors, a caller can tell
    (of(RAISES_A), of(RAISES_A), False),
    (add(read("n"), num(1)), of(SET), True),   # nor is it after a failed check
    (of(FAILS), of(PURE), False),
    (add(read("n"), num(1)), of(ANY), True),
    (of(SET), of(FAILS), True),
    (of(HIDES), of(HIDES), True),              # each may write something out
    (of(HIDES), of(SAY), True),
    (of(HIDES), of(SET), True),
    (of(SET), of(HIDES), True),
    (of(HIDES), of(PURE), False),
    # What a function does to its own variables nobody sees after an error.
    (add(read("n"), num(1)), Block((Store(Local("n"), num(1)),), num(2)), True),
    (add(num(2), num(1)), Block((Store(Local("n"), num(1)),), num(2)), False),
    (read("n"), Block((Store(Local("n"), num(1)),), num(2)), True),
])
def test_an_operand_runs_first_when_the_order_shows(a: Value, b: Value, runs_first: bool) -> None:
    assert len(first(add(a, b))) == runs_first


def test_everything_before_a_saved_operand_that_conflicts_is_saved_too() -> None:
    # As a whole, with what it does itself: the check.
    assert first(add(add(of(SAY, 1), of(PURE)), of(SAY, 2))) == [
        "add[overflow](#1 call say(#0 1:i32), #3 call pure(#2 1:i32)):i32"]
    # 1, 2, 3 in this order, however deep they stand.
    assert first(add(of(SAY, 1), add(of(SAY, 2), of(SAY, 3)))) == [
        "call say(#0 1:i32)", "call say(#2 2:i32)"]


def ordered(a: Value, b: Value) -> Value:
    """`two(b=..., a=...)`"""
    return replace(two(a, b), order=(1, 0))


def test_a_call_by_name_saves_by_the_order_it_says() -> None:
    assert first(two(of(SAY, 1), of(SAY, 2))) == ["call say(#0 1:i32)"]
    assert first(ordered(of(SAY, 1), of(SAY, 2))) == ["call say(#2 2:i32)"]
    # Nobody can tell which of two sums runs first.
    assert first(ordered(add(read("n"), num(1)), add(read("n"), num(2)))) == []
    assert first(ordered(of(SET), Read(G))) == ["read @G"]
    assert first(ordered(Read(G), of(SET))) == ["call set(#1 1:i32)"]


def test_saved_operands_stand_in_the_order_they_run() -> None:
    assert first(ordered(add(of(SAY, 1), of(SAY, 2)), of(SAY, 3))) == [
        "call say(#5 3:i32)", "call say(#0 1:i32)"]


def test_an_operand_that_is_a_block_is_saved_as_a_whole() -> None:
    says = Block((ExprStmt(of(SAY, 1)),), num(1))
    [saved] = first(add(says, of(SAY, 2)))
    assert saved.startswith("block {") and "call say(" in saved
    # What its value reads counts, too.
    [saved] = first(add(Block((), Read(G)), of(SET)))
    assert "read @G" in saved
    # A store in it is one more thing that the order shows.
    _, fn, r = result(f(Store(Local("x"), num(0)), Return(add(
        read("x"), Block((Store(Local("x"), num(1)),), read("x")))), x=I32))
    top = fn.statements[1]
    assert [n for n, _ in r.saves[top.number].operands] == [top.value.args[0].number]


def test_a_body_inside_an_operand_counts_as_a_part_of_it() -> None:
    for s in (If(read("c"), (ExprStmt(of(SAY)),)), If(read("c"), (), (ExprStmt(of(SAY)),)),
              While(read("c"), (ExprStmt(of(SAY)),)), If(less(of(SAY), num(1)), ()),
              While(less(of(SAY), num(1)), ()), Store(Local("x"), of(SAY))):
        fn = f(Return(add(Block((s,), num(1)), of(SAY, 2))), params=(("c", BOOL),), x=I32)
        _, fn, r = result(fn)
        assert len(r.saves[fn.statements[0].number].operands) == 1


def test_what_an_operand_does_is_what_any_part_of_it_does() -> None:
    def same(a: Value, b: Value) -> Value:
        return op("eq", a, b, type=BOOL)

    # Without a check, which would conflict on its own.
    quiet, says = less(of(PURE), num(1)), less(of(SAY, 2), num(1))
    for second in (same(quiet, says), same(says, quiet)):
        _, fn, r = result(f(Return(same(less(of(SAY, 1), num(1)), second)), result=BOOL))
        [(saved, _)] = r.saves[fn.statements[0].number].operands
        assert saved == fn.statements[0].value.args[0].number


def test_a_right_side_that_may_not_run_keeps_its_own() -> None:
    v = Logic(LogicOp.OR, less(of(SAY, 1), of(SAY, 2)), less(of(SAY, 3), of(SAY, 4)))
    program, fn, r = result(f(Return(v), result=BOOL))
    logic = fn.statements[0].value
    assert [n for n, _ in r.saves[fn.statements[0].number].operands] == [logic.a.args[0].number]
    assert [n for n, _ in r.saves[logic.b.number].operands] == [logic.b.args[0].number]


def test_a_right_side_that_does_something_is_a_part_of_its_operand() -> None:
    """Whether it runs or not: what it conflicts with has to know of it."""
    for op_ in LogicOp:
        prints = Logic(op_, less(num(1), num(2)), less(of(SAY), num(3)))
        [saved] = first(op("eq", prints, less(of(SAY, 5), num(6)), type=BOOL), BOOL)
        assert saved.startswith(f"{op_.value}(") and "call say(" in saved
        assert first(op("eq", prints, less(of(PURE), num(6)), type=BOOL), BOOL) == []


def test_a_left_side_that_does_something_is_a_part_of_its_operand() -> None:
    for op_ in LogicOp:
        prints = Logic(op_, less(of(SAY), num(3)), less(num(1), num(2)))
        [saved] = first(op("eq", prints, less(of(SAY, 5), num(6)), type=BOOL), BOOL)
        assert saved.startswith(f"{op_.value}(")


def test_each_statement_inside_an_operand_counts() -> None:
    quiet, says = ExprStmt(of(PURE)), ExprStmt(of(SAY))
    for steps in ((quiet, says), (says, quiet)):
        assert len(first(two(Block(steps, num(1)), of(SAY, 2)))) == 1


def test_a_value_that_two_passes_meet_is_one_gap() -> None:
    fn = number(f(Return(num(1))))
    found = Gathered()
    for _ in range(2):
        with found.within(fn):
            raise NotAnalyzed(fn.statements[0])
    with pytest.raises(Gaps) as e:
        found.tell()
    assert len(e.value.found) == 1


def test_the_steps_of_a_block_are_units_of_their_own() -> None:
    block = Block((Store(Local("t"), add(of(SAY, 1), of(SAY, 2))),),
                  add(read("t"), add(of(SAY, 3), of(SAY, 4))))
    _, fn, r = result(f(Return(block), t=I32))
    v = fn.statements[0].value
    assert [len(r.saves[k].operands) for k in (v.body[0].number, v.value.number)] == [1, 1]
    assert r.saves[fn.statements[0].number].operands == ()


def test_every_unit_has_an_answer() -> None:
    _, fn, r = result(f(If(both(less(read("n"), num(1)), less(read("n"), num(2))),
                           (Return(num(1)),)),
                        While(less(read("n"), num(1)), (Store(Local("n"), num(1)),)),
                        Return(num(2))))
    branch, loop, last = fn.statements
    assert set(r.saves) == {branch.cond.number, branch.cond.b.number, branch.then[0].number,
                            loop.cond.number, loop.body[0].number, last.number}


def test_how_each_value_can_fail() -> None:
    _, fn, r = result(f(Return(add(of(ANY), of(PURE)))))
    top = fn.statements[0].value
    assert dict(r.fails) == {top.number: {Failure.CHECK}, top.args[0].number: {Failure.ANY},
                             top.args[1].number: frozenset()}


# ------------------------------------------------------ where a variable lives

def slots(*body: Stmt, **locals: Any) -> tuple[Any, dict[str, Slot]]:
    _, fn, r = result(f(*body, Return(num(0)), **locals))
    return fn, dict(r.slots)


def test_a_variable_lives_around_all_that_names_it() -> None:
    x, y = Local("x"), Local("y")
    fn, found = slots(
        While(less(read("n"), num(1)), (
            If(less(read("n"), num(2)), (Store(x, num(1)),), (Store(x, num(2)), Store(y, num(1)))),
            Store(Local("n"), read("x")))), x=I32, y=I32)
    loop = fn.statements[0]
    assert found == {"x": Slot(BodyId(loop.number), 0, loop.body[0].number),
                     "y": Slot(BodyId(loop.body[0].number, BodyPart.ELSE), 0,
                               loop.body[0].orelse[1].number, starts=True)}


def test_one_that_a_condition_names_lives_outside_the_loop() -> None:
    fn, found = slots(Store(Local("x"), num(0)), While(less(read("x"), num(1)), (
        Store(Local("x"), num(1)),)), x=I32)
    assert found == {"x": Slot(BodyId(), 0, fn.statements[0].number, starts=True)}


def test_places_in_one_list_are_numbered_as_they_come() -> None:
    fn, found = slots(Store(Local("b"), num(0)), Store(Local("a"), read("b")), a=I32, b=I32)
    b, a, _ = (s.number for s in fn.statements)
    assert found == {"b": Slot(BodyId(), 0, b, starts=True), "a": Slot(BodyId(), 1, a, starts=True)}


def test_a_variable_is_declared_at_the_first_statement_that_names_it() -> None:
    x, y = Local("x"), Local("y")
    # The value of a store names one before the store itself.
    fn, found = slots(Store(y, Block((Store(x, num(1)),), read("x"))), Store(x, num(2)),
                      x=I32, y=I32)
    at = fn.statements[0].number
    assert found == {"x": Slot(BodyId(), 0, at), "y": Slot(BodyId(), 1, at, starts=True)}
    fn, found = slots(Store(x, Block((Store(x, num(1)),), read("x"))), x=I32)
    assert found == {"x": Slot(BodyId(), 0, fn.statements[0].number)}
    # Two lists that are done lie between the first name and the second.
    fn, found = slots(ExprStmt(num(0)), If(LOOP, (While(LOOP, (Store(x, num(1)),)),)),
                      ExprStmt(read("x")), ExprStmt(read("x")), x=I32)
    assert found == {"x": Slot(BodyId(), 0, fn.statements[1].number)}
    # Only the value of a block names it.
    inner = Block((Store(x, num(1)),), read("x"))
    fn, found = slots(ExprStmt(Block((ExprStmt(num(0)),), two(inner, read("x")))), x=I32)
    block = fn.statements[0].value
    assert found == {"x": Slot(BodyId(block.number), 0, block.value.number)}


def test_a_hidden_variable_lives_where_any_other_does() -> None:
    block = Block((Store(Local("h"), of(PURE)),), two(read("h"), read("h")))
    fn = f(If(less(block, num(1)), ()), Return(num(0)), h=I32)
    _, fn, r = result(replace(fn, locals=(LocalDecl("h", I32, LocalKind.HIDDEN),)))
    around = fn.statements[0].cond.args[0]
    assert dict(r.slots) == {
        "h": Slot(BodyId(around.number), 0, around.body[0].number, starts=True)}


def test_a_variable_that_nothing_names_lives_nowhere() -> None:
    assert slots(x=I32)[1] == {}


# -------------------------------------------------------- a loop over numbers

def counting(*body: Stmt, start: Value = num(0), stop: Value = read("n"),
             step: Value = num(1), name: str = "i") -> ForEach:
    return ForEach(Local(name), Count(start, stop, step), body)


def counters(fn: FunctionDecl) -> list[tuple[bool, Counter]]:
    """Of each loop whether its variable lives in its body, and where it counts."""
    _, fn, r = result(fn)
    loops = [n for n in walk(fn.statements) if isinstance(n, ForEach)]
    assert set(r.counter) == {n.number for n in loops}
    return [(n.local.name in r.slots and r.slots[n.local.name].body == BodyId(n.number),
             r.counter[n.number]) for n in loops]


def test_a_loop_counts_in_its_variable_where_nothing_shows_it() -> None:
    i = Local("i")
    use, change = ExprStmt(read("i")), Store(i, num(5))
    same, own, outside = ((True, Counter.SAME), (True, Counter.SEPARATE),
                          (False, Counter.SEPARATE))
    for body, expected in (
            ((counting(),), [same]),
            ((counting(use),), [same]),
            ((counting(use, If(LOOP, (Break(),)), Continue()),), [same]),
            ((counting(While(LOOP, (use,))),), [same]),
            # Changed in the body, however deep.
            ((counting(change),), [own]),
            ((counting(If(LOOP, (), (While(LOOP, (change,)),))),), [own]),
            ((counting(ExprStmt(Block((change,), num(1)))),), [own]),
            # Named outside: after the loop, before it, or by what it goes by itself.
            ((counting(), use), [outside]),
            ((Store(i, num(3)), counting(use)), [outside]),
            *(((Store(i, num(3)), counting(**{part: read("i")})), [outside])
              for part in ("start", "stop", "step")),
            ((counting(**{"stop": Block((change,), num(1))}),), [outside]),
            # A loop inside stores to it, too, and one after it needs it declared outside both.
            ((counting(counting()),), [own, outside]),
            ((counting(), counting()), [outside, outside]),
            ((If(LOOP, (counting(),), (counting(),)),), [outside, outside]),
            ((counting(counting(ExprStmt(add(read("i"), read("j"))), name="j")),), [same, same]),
    ):
        fn = f(*body, Return(num(0)), i=I32, **({"j": I32} if len(expected) == 2 else {}))
        assert counters(fn) == expected, body


def test_a_parameter_is_no_variable_of_a_loop_inside_the_function() -> None:
    for stop in (read("n"), num(3)):
        assert counters(f(counting(stop=stop, name="n"), Return(num(0)))) == [
            (False, Counter.SEPARATE)]


def test_what_a_loop_goes_by_lives_outside_it() -> None:
    block = Block((Store(Local("x"), num(1)),), read("x"))
    _, fn, r = result(f(counting(stop=block), Return(num(0)), i=I32, x=I32))
    loop = fn.statements[0]
    assert dict(r.slots) == {
        "x": Slot(BodyId(loop.source.stop.number), 0, loop.source.stop.body[0].number,
                  starts=True),
        "i": Slot(BodyId(loop.number), 0, loop.number, starts=True)}


def test_what_a_loop_goes_by_are_units_of_their_own() -> None:
    """Each is a statement of the output: nothing of one has to wait for another."""
    both_say = add(of(SAY, 1), of(SAY, 2))
    _, fn, r = result(f(counting(start=both_say, stop=both_say, step=of(SAY)),
                        Return(num(0)), i=I32))
    c = fn.statements[0].source
    assert [len(r.saves[v.number].operands) for v in (c.start, c.stop, c.step)] == [1, 1, 0]


@pytest.mark.parametrize("step, fails", [
    (num(1), set()), (num(-1), set()), (num(2), set()), (num(-3), set()),
    (num(0), {"range() arg 3 must not be zero"}),
    (read("n"), {"range() arg 3 must not be zero"}),
])
def test_how_a_loop_over_numbers_can_fail(step: Value, fails: set[Any]) -> None:
    assert does(f(counting(step=step), Return(num(0)), i=I32)) == effects(fails=frozenset(fails))


def test_a_loop_does_what_its_parts_do() -> None:
    for body in ((counting(ExprStmt(of(SAY))),), (counting(stop=of(SAY)),),
                 (counting(Break(), ExprStmt(of(SAY))),)):
        assert does(f(*body, Return(num(0)), i=I32)) == effects(output=True)
    # It changes its variable: an operand that reads it before has to run first.
    block = Block((counting(),), num(2))
    fn = f(Store(Local("i"), num(1)), Return(add(read("i"), block)), i=I32)
    _, fn, r = result(fn)
    last = fn.statements[1]
    assert [n for n, _ in r.saves[last.number].operands] == [last.value.args[0].number]


# ---------------------------------------------------------- what has no answer

def gaps(*functions: FunctionDecl) -> list[tuple[str, int | None, str]]:
    """What the analysis does not know: function, line and text of each."""
    with pytest.raises(Gaps) as e:
        analyzed(*functions)
    assert all(isinstance(g, NotAnalyzed) for g in e.value.found)
    return [(g.function.name if g.function else "", g.line, g.what) for g in e.value.found]


LOOP = less(read("n"), num(1))
GONE = Clear(Local("n"))


def test_an_unknown_question_is_an_error() -> None:
    assert gaps(f(While(LOOP, (Clear(Local("n")),)), result=UNIT)) == [("f", None, "a `del`")]
    end = "f, which may end without a result,"
    assert gaps(f(If(LOOP, (Return(num(1)),)))) == [("f", None, end)]
    # Nothing at all is a body, too.
    assert gaps(f()) == [("f", None, end)]


def test_every_gap_of_a_program_is_told() -> None:
    text = ExprStmt(call(PRINTS.id, num(1), gives=Char()))
    shift = ExprStmt(op("shl", read("n"), num(2), checks=("overflow", "range")))
    g = replace(f(Return(read("n"))), id=FuncId("main", None, "g"))
    assert gaps(PRINTS, f(While(LOOP, (GONE, shift, text, If(LOOP, (GONE,)))),
                          result=UNIT), g, func("h", result=I32)) == [
        ("f", None, "a `del`"), ("f", None, "the operator <<"),
        ("f", None, "a value of the type char"), ("f", None, "a `del`"),
        ("h", None, "h, which may end without a result,")]


def test_what_a_condition_has_says_nothing_about_its_statements() -> None:
    asked = call(LENGTH.id, call(PRINTS.id, num(1), gives=Char()), gives=I32)
    asks = less(asked, num(1))
    for s in (While(LOOP, (If(asks, (GONE,), (GONE,)),)), While(asks, (GONE, GONE)),
              *(ForEach(Local("i"), Count(*(asked if k == at else num(1) for k in range(3))),
                        (GONE, GONE)) for at in range(3))):
        assert [what for *_, what in gaps(PRINTS, LENGTH, f(s, Return(num(1)), i=I32))] == [
            "a value of the type char", "a `del`", "a `del`"]


PRINTS = replace(SAY, id=FuncId("lib", None, "prints"), result=Char())
LENGTH = replace(PURE, id=FuncId("lib", None, "length"), params=(ParamDecl("a", Char()),))
TAKES_NONE = replace(PURE, id=FuncId("lib", None, "takes"), params=(ParamDecl("a", UNIT),))
NOTHING = replace(PURE, id=FuncId("lib", None, "nothing"), result=UNIT)


@pytest.mark.parametrize("fn, what", [
    (f(ExprStmt(Literal("a", Char())), result=UNIT), "a value of the type char"),
    (f(ExprStmt(Literal("a", Char())), result=UNIT, s=Char()), "the type char"),
    (f(result=UNIT, params=(("s", Char()),)), "the type char"),
    # `None` is a result, and no value of a variable.
    (f(ExprStmt(call(TAKES_NONE.id, call(NOTHING.id, num(1), gives=UNIT), gives=I32)),
       result=UNIT), "a value of the type None"),
])
def test_only_types_that_have_rules_get_through(fn: FunctionDecl, what: str) -> None:
    assert [w for *_, w in gaps(PRINTS, NOTHING, TAKES_NONE, fn)][0] == what


def test_an_error_stands_at_the_line_of_what_is_around_it() -> None:
    """Not at that of the statement before it."""
    fn = number(f(Store(Local("n"), num(1)), While(LOOP, (Break(),)), result=UNIT),
                lambda n: {Store: 7, While: 8}.get(type(n)))
    found = Gathered()
    with found.within(fn):
        raise NotAnalyzed(next(n for n in walk(fn.statements) if isinstance(n, Break)))
    # A variable has no number of its own, an `if` no line here.
    with found.within(fn, fn.statements[0]):
        raise NotAnalyzed(Local("n"))
    with found.within(fn):
        raise NotAnalyzed("all of it")
    with pytest.raises(Gaps) as e:
        found.tell()
    assert [(g.function, g.line, str(g)) for g in e.value.found] == [
        (fn.id, 8, "a `break` is not supported yet"),
        (fn.id, 7, "a variable is not supported yet"),
        (fn.id, None, "all of it is not supported yet")]


def test_a_place_that_no_pass_knows_stands_where_it_is_used() -> None:
    c = ClassDecl(ClassId("main", "C"), (), (FieldDecl("x", I32),))
    o = Global("main", None, "O")
    fn = number(f(Store(Field(o, "x"), num(1)), ExprStmt(Read(Field(o, "x"))), result=UNIT),
                lambda n: {Store: 3, ExprStmt: 4}.get(type(n)))
    program = Program((Module("main"),), (fn,), (c,), (), (GlobalDecl(o, ClassType(c.id)),),
                      "main")
    assert check(program) == ()
    with pytest.raises(Gaps) as e:
        analyze(program)
    assert [(g.line, g.what) for g in e.value.found] == [(3, "an attribute"), (4, "an attribute")]


def test_a_check_that_no_pass_knows_is_told_each_time() -> None:
    shift = op("shl", read("n"), read("n"), checks=("overflow", "range"))
    assert gaps(f(Store(G, shift), Store(G, num(1)), Store(G, shift), result=UNIT)) == [
        ("f", STORE_LINE, "the operator <<"), ("f", STORE_LINE, "the operator <<")]


@pytest.mark.parametrize("said, why", [
    ({"writes": frozenset({(Path(0), Change.REPLACES)})}, "which changes what it is given"),
    ({"writes": frozenset({(Path(0, ("x",)), Change.REPLACES)})},
     "which reads or changes a part of an object"),
    ({"reads": frozenset({Path(G, ("x",))})}, "which reads or changes a part of an object"),
    ({"writes": frozenset({(AnyPath(ClassId("main", "C"), "x"), Change.REPLACES)})},
     "which reads or changes a part of an object"),
    ({"keeps": frozenset({(Path(0), Path(0))})}, "which keeps or lends an object"),
    ({"result_from": frozenset({Path(0)})}, "which keeps or lends an object"),
    ({"writes": frozenset({(Path(G), Change.RESIZES)})}, "which adds or removes elements"),
])
def test_what_is_declared_and_has_no_answer_is_an_error(said: dict[str, Any], why: str) -> None:
    """At each call, and only there."""
    odd = replace(PURE, id=FuncId("lib", None, "odd"), body=NativeFunction(effects(**said)))
    program = Program((Module("lib"), Module("main")), (odd, number(
        f(Return(add(of(odd), of(odd)))), lambda n: 3 if isinstance(n, Return) else None)),
        (), (), (GlobalDecl(G, I32),), "main")
    with pytest.raises(Gaps) as e:
        analyze(program)
    assert [(g.line, g.what) for g in e.value.found] == [(3, f"a call of odd, {why},")]
    analyze(replace(program, functions=(odd,)))


def test_a_declared_read_of_a_parameter_is_no_more_than_the_call_does() -> None:
    reads = replace(PURE, id=FuncId("lib", None, "reads"),
                    body=NativeFunction(effects(reads=frozenset({Path(0)}))))
    assert does(f(Return(of(reads))), reads) == effects()


def test_what_is_declared_of_a_function_of_the_library_counts() -> None:
    writes = replace(PURE, id=FuncId("lib", None, "writes"), body=NativeFunction(
        effects(writes=frozenset({(Path(G), Change.REPLACES)}))))
    reads = replace(PURE, id=FuncId("lib", None, "reads"), body=NativeFunction(
        effects(reads=frozenset({Path(G)}))))
    assert does(f(Return(add(of(writes), of(reads)))), writes, reads) == effects(
        reads=frozenset({Path(G)}), writes=frozenset({(Path(G), Change.REPLACES)}),
        fails=frozenset({Failure.CHECK}))
    _, fn, r = result(f(Return(two(of(reads), of(writes)))), writes, reads)
    assert len(r.saves[fn.statements[0].number].operands) == 1


def test_a_program_without_variables_of_a_module() -> None:
    """There is nothing that a call may write, and still the order of two shows."""
    for b, saved in ((ANY, 1), (HIDES, 1), (PURE, 0)):
        program = Program((Module("lib"), Module("main")), (ANY, HIDES, PURE, number(
            f(Return(less(of(ANY), of(b))), result=BOOL))), (), (), (), "main")
        r = analyze(program).results[FuncId("main", None, "f")]
        assert [len(s.operands) for s in r.saves.values()] == [saved]
    # A check that fails, and a call that may print.
    for v in (less(add(read("n"), num(1)), of(HIDES)), less(of(HIDES), add(read("n"), num(1)))):
        program = Program((Module("lib"), Module("main")), (HIDES, number(
            f(Return(v), result=BOOL))), (), (), (), "main")
        r = analyze(program).results[FuncId("main", None, "f")]
        assert [len(s.operands) for s in r.saves.values()] == [1]


@pytest.mark.parametrize("decl, what", [
    (GlobalDecl(Global("main", "C", "V"), I32), "V, a variable of a class,"),
    (GlobalDecl(Global("main", None, "V"), I32, bindings={
        "cpp": Binding(BindingKind.FUNCTION, "v")}), "V, a native variable,"),
])
def test_a_variable_of_another_kind_is_an_error(decl: GlobalDecl, what: str) -> None:
    program = Program((Module("main"),), (), (ClassDecl(ClassId("main", "C"), (), ()),), (),
                      (decl,), "main")
    assert check(program) == ()
    with pytest.raises(Gaps) as e:
        analyze(program)
    assert [(g.function, g.line, g.what) for g in e.value.found] == [(None, None, what)]


def test_a_method_is_an_error() -> None:
    fn = f(Return(num(1)))
    program = Program((Module("main"),), (number(replace(fn, id=FuncId("main", "C", "f"))),),
                      (ClassDecl(ClassId("main", "C"), (), ()),), (), (), "main")
    with pytest.raises(Gaps, match="f, a method, is not supported yet"):
        analyze(program)


def test_an_operation_may_be_on_two_types() -> None:
    long = Literal(1, FixedInt(64))
    program = Program((Module("main"),), (number(f(ExprStmt(less(num(1), long)), result=UNIT)),),
                      (), (), (GlobalDecl(G, I32),), "main")
    analyze(program)


def test_a_conversion_fails_only_where_it_is_checked() -> None:
    for to, checked in ((FixedInt(8), True), (FixedInt(64), False)):
        _, fn, found = result(f(ExprStmt(Convert(read("n"), to, checked)), Return(read("n"))))
        assert dict(found.fails) == (
            {fn.statements[0].value.number: {Failure.CHECK}} if checked else {})


def test_a_float_that_becomes_a_whole_number_can_fail_in_two_ways() -> None:
    assert does(f(Return(WHOLE))) == effects(
        fails=frozenset({Failure.CHECK, "cannot convert float NaN to integer"}))


def test_every_kind_of_node_has_words() -> None:
    kinds = {c for base in (Place, Value, Stmt) for c in base.__subclasses__()}
    assert kinds == set(WORDS)
    assert set(SIGNS) == set(Operation)


def test_a_type_is_named_as_the_user_writes_it() -> None:
    p, t = ClassType(ClassId("main", "P")), TypeVar("T")
    names = {I32: "int32", FixedInt(8, False): "uint8", Float(): "float", Float(32): "float32",
             BOOL: "bool", Char(): "char", Str(): "str", Bytes(): "bytes", BigInt(): "int",
             UNIT: "None", p: "P", Ref(p): "P", Ref(p, readonly=True): "readonly[P]",
             t: "T", Borrowed(t): "T",
             ClassType(ClassId("tpy", "Array"), (p, 3)): "Array[P, 3]"}
    assert [type_name(x) for x in names] == list(names.values())
    assert {type(x) for x in names} == set(Type.__subclasses__())


@pytest.mark.parametrize("backwards", [False, True])
def test_a_long_way_of_calls_does_what_its_end_does(backwards: bool) -> None:
    names = [f"f{k}" for k in range(3000)]
    functions = [func(name, result=UNIT, body=(ExprStmt(
        call(FuncId("main", None, names[k - 1]), gives=UNIT) if k else of(SAY)),))
        for k, name in enumerate(names)]
    found = analyzed(*(reversed(functions) if backwards else functions))[1].results
    assert all(found[fn.id].summary.effects == effects(output=True) for fn in functions)


def test_only_those_in_a_circle_do_what_all_of_it_does() -> None:
    def calls(name: str, *others: str, more: tuple[Stmt, ...] = ()) -> FunctionDecl:
        return func(name, result=UNIT, body=(*(ExprStmt(call(
            FuncId("main", None, o), gives=UNIT)) for o in others), *more))

    own = {name: (Store(Global("main", None, f"V{name}"), num(1)),) for name in "abcdefghijk"}
    # a <-> b -> c <-> d -> e <-> f -> g -> h, and i -> j -> k -> i, which goes on to h.
    ways = {"a": "b", "b": "ac", "c": "d", "d": "ce", "e": "f", "f": "ge", "g": "h", "h": "",
            "i": "j", "j": "k", "k": "ih"}
    program = Program((Module("main"),), tuple(
        number(calls(name, *to, more=own[name])) for name, to in ways.items()), (), (),
        tuple(GlobalDecl(Global("main", None, f"V{name}"), I32) for name in own), "main")
    reaches = {"a": "abcdefgh", "b": "abcdefgh", "c": "cdefgh", "d": "cdefgh", "e": "efgh",
               "f": "efgh", "g": "gh", "h": "h", **dict.fromkeys("ijk", "hijk")}
    for functions in (program.functions, program.functions[::-1]):
        found = analyze(replace(program, functions=functions)).results
        assert {f.name: "".join(sorted(p.root.name[1:] for p, _ in r.summary.effects.writes))
                for f, r in found.items()} == reaches
