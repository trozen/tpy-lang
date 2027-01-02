"""A function as blocks: Python's order step by step."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from analyze_samples import (
    PURE, SAY, G, SET, add, analyzed, both, effects, f, less, of, two,
)
from thir_samples import BOOL, I32, UNIT, call, num, op, read
from tpy_mir import to_text
from tpy_thir import (
    Block, Break, Continue, Convert, Count, ExprStmt, FixedInt, ForEach, FuncId, FunctionDecl, If,
    Literal, Local, Logic, LogicOp, NativeFunction, Read, Return, Store, Value, While,
)


def text(fn: FunctionDecl, *more: FunctionDecl) -> str:
    program, found = analyzed(fn, *more)
    [body] = [b for b in found.bodies if b.function == fn.id]
    return to_text(program, body)


def test_a_check_ends_its_block() -> None:
    assert text(f(Return(add(read("n"), num(1))))) == """\
body f
  locals _t0: i32, _t2: i32
  bb0:
    #0 _t0 = #0 read n
    invoke _t2 = #2 add[overflow](read _t0, #1 1:i32):i32, ok -> bb1, thrown _e -> bb2
  bb1:
    #3 return read _t2
  bb2:
    fail _e
"""


def test_only_a_checked_conversion_ends_its_block() -> None:
    small = text(f(ExprStmt(Convert(read("n"), FixedInt(8), True)), Return(num(1))))
    assert "invoke _t1 = #1 convert checked i8(read _t0), ok -> bb1, thrown _e -> bb2" in small
    large = text(f(ExprStmt(Convert(read("n"), FixedInt(64))), Return(num(1))))
    assert "_t1 = #1 convert i64(read _t0)" in large and "invoke" not in large


def test_a_right_side_runs_only_where_the_left_does_not_decide() -> None:
    assert text(f(If(both(less(read("n"), num(1)), less(read("n"), num(2))),
                     (Return(num(1)),)), Return(num(2)))) == """\
body f
  locals _t0: i32, _t2: bool, _t3: i32, _t5: bool
  bb0:
    #0 _t0 = #0 read n
    _t2 = #2 lt(read _t0, #1 1:i32):bool
    #7 branch read _t2 ? bb4 : bb2
  bb1:
    #9 return #8 1:i32
  bb2:
    goto bb3
  bb3:
    #11 return #10 2:i32
  bb4:
    #3 _t3 = #3 read n
    _t5 = #5 lt(read _t3, #4 2:i32):bool
    #7 branch read _t5 ? bb1 : bb2
"""


def test_a_loop_comes_back_to_its_condition() -> None:
    assert text(f(While(op("lt", read("n"), num(1), type=BOOL),
                        (Store(Local("n"), num(1)),)), result=UNIT)) == """\
body f
  locals _t0: i32, _t2: bool
  bb0:
    goto bb1
  bb1:
    #0 _t0 = #0 read n
    _t2 = #2 lt(read _t0, #1 1:i32):bool
    #3 branch read _t2 ? bb2 : bb3
  bb2:
    #5 n = #4 1:i32
    goto bb1
  bb3:
    return
"""


def test_arguments_by_name_run_in_the_order_of_the_call() -> None:
    # `two(b=n + 1, a=n + 2)`
    v = replace(two(add(read("n"), num(2)), add(read("n"), num(1))), order=(1, 0))
    assert text(f(Return(v))) == """\
body f
  locals _t3: i32, _t5: i32, _t0: i32, _t2: i32, _t6: i32
  bb0:
    #3 _t3 = #3 read n
    invoke _t5 = #5 add[overflow](read _t3, #4 1:i32):i32, ok -> bb1, thrown _e -> bb4
  bb1:
    #0 _t0 = #0 read n
    invoke _t2 = #2 add[overflow](read _t0, #1 2:i32):i32, ok -> bb2, thrown _e -> bb4
  bb2:
    invoke _t6 = #6 call two(read _t2, read _t5), ok -> bb3, thrown _e -> bb4
  bb3:
    #7 return read _t6
  bb4:
    fail _e
"""


def test_what_nothing_leads_to_is_left_out() -> None:
    found = text(f(While(Literal(True, BOOL), (Return(num(1)),))))
    assert "bb1" in found and "branch" not in found and found.count("return") == 1


def test_a_variable_of_a_module_is_read_when_its_turn_comes() -> None:
    lines = text(f(Return(add(Read(G), of(SET))))).splitlines()
    read_at = next(k for k, line in enumerate(lines) if "read @G" in line)
    assert read_at < next(k for k, line in enumerate(lines) if "call set" in line)
    assert "= #0 read @G" in "\n".join(lines)


def test_every_read_is_a_step_of_its_own() -> None:
    """So it has its value from where Python reads, whatever a later step does."""
    for v in (Read(G), add(Read(G), of(PURE)), add(of(PURE), Read(G)), add(Read(G), num(1))):
        assert re.search(r"\n    #\d _t\d = #\d read @G\n", text(f(Return(v))))


def test_names_of_the_blocks_are_none_of_the_program() -> None:
    fn = f(Store(Local("_t2"), num(1)), Store(Local("_e"), num(2)),
           Return(add(read("_t2"), read("_e"))), _t2=I32, _e=I32)
    assert text(fn) == """\
body f
  locals named _t2: i32, named _e: i32, _t4: i32, _t5: i32, _t6: i32
  bb0:
    #1 _t2 = #0 1:i32
    #3 _e = #2 2:i32
    #4 _t4 = #4 read _t2
    #5 _t5 = #5 read _e
    invoke _t6 = #6 add[overflow](read _t4, read _t5):i32, ok -> bb1, thrown __e -> bb2
  bb1:
    #7 return read _t6
  bb2:
    fail __e
"""
    fn = f(ExprStmt(num(1)), Return(read("_t2")), params=(("_t2", I32),))
    assert "#2 __t2 = #2 read _t2\n    #3 return read __t2\n" in text(fn)


def test_the_value_of_a_saved_block_is_kept() -> None:
    block = Block((Store(Local("x"), num(1)),), Read(G))
    lines = text(f(Return(add(block, of(SET))), x=I32)).splitlines()
    kept = next(k for k, line in enumerate(lines) if "read @G" in line)
    assert "_t" in lines[kept] and kept < next(
        k for k, line in enumerate(lines) if "call set" in line)


def test_a_saved_block_that_gives_a_variable_is_kept_too() -> None:
    block = Block((Store(Local("x"), of(SAY)),), read("x"))
    assert re.search(r"_t\d+ = #\d+ read x\n", text(f(Return(add(block, of(SAY))), x=I32)))


def test_a_failing_end_stands_only_where_something_can_fail() -> None:
    dead = While(Literal(True, BOOL), (Return(num(1)),))
    assert "fail" not in text(f(dead, Return(add(read("n"), num(1)))))


def test_a_call_without_a_result_ends_its_block() -> None:
    quiet = FunctionDecl(FuncId("lib", None, "quiet"), (), UNIT, NativeFunction(effects()),
                         may_interrupt=False)
    assert text(f(ExprStmt(call(quiet.id, gives=UNIT)), result=UNIT), quiet) == """\
body f
  bb0:
    invoke #0 call quiet(), ok -> bb1, thrown _e -> bb2
  bb1:
    return
  bb2:
    fail _e
"""


def test_an_if_runs_one_of_its_two_bodies() -> None:
    assert text(f(If(read("c"), (Store(Local("x"), num(1)),), (Store(Local("x"), num(2)),)),
                  Return(read("x")), params=(("c", BOOL),), x=I32)) == """\
body f
  locals x: i32, _t0: bool, _t6: i32
  bb0:
    #0 _t0 = #0 read c
    #1 branch read _t0 ? bb1 : bb2
  bb1:
    #3 x = #2 1:i32
    goto bb3
  bb2:
    #5 x = #4 2:i32
    goto bb3
  bb3:
    #6 _t6 = #6 read x
    #7 return read _t6
"""


def test_a_right_side_of_an_or_runs_only_where_the_left_is_false() -> None:
    either = Logic(LogicOp.OR, read("a"), read("b"))
    assert text(f(If(either, (Return(num(1)),)), Return(num(2)),
                  params=(("a", BOOL), ("b", BOOL)))) == """\
body f
  locals _t0: bool, _t1: bool
  bb0:
    #0 _t0 = #0 read a
    #3 branch read _t0 ? bb1 : bb4
  bb1:
    #5 return #4 1:i32
  bb2:
    goto bb3
  bb3:
    #7 return #6 2:i32
  bb4:
    #1 _t1 = #1 read b
    #3 branch read _t1 ? bb1 : bb2
"""


def test_a_not_swaps_the_two_ways() -> None:
    either = op("not", Logic(LogicOp.OR, read("a"), read("b")), type=BOOL)
    assert text(f(If(either, (Return(num(1)),)), Return(num(2)),
                  params=(("a", BOOL), ("b", BOOL)))) == """\
body f
  locals _t0: bool, _t1: bool
  bb0:
    #0 _t0 = #0 read a
    #4 branch read _t0 ? bb2 : bb4
  bb1:
    #6 return #5 1:i32
  bb2:
    goto bb3
  bb3:
    #8 return #7 2:i32
  bb4:
    #1 _t1 = #1 read b
    #4 branch read _t1 ? bb2 : bb1
"""


def test_an_and_and_a_block_are_operands() -> None:
    block = Block((Store(Local("x"), num(1)),), read("x"))
    same = op("eq", both(read("a"), read("b")), less(block, num(2)), type=BOOL)
    assert text(f(Return(same), result=BOOL, params=(("a", BOOL), ("b", BOOL)), x=I32)) == """\
body f
  locals x: i32, _t2: bool, _t0: bool, _t1: bool, _t5: i32, _t8: bool, _t9: bool
  bb0:
    #0 _t0 = #0 read a
    branch read _t0 ? bb4 : bb3
  bb1:
    #4 x = #3 1:i32
    #5 _t5 = #5 read x
    _t8 = #8 lt(read _t5, #7 2:i32):bool
    _t9 = #9 eq(read _t2, read _t8):bool
    #10 return read _t9
  bb2:
    #2 _t2 = True:bool
    goto bb1
  bb3:
    #2 _t2 = False:bool
    goto bb1
  bb4:
    #1 _t1 = #1 read b
    branch read _t1 ? bb2 : bb3
"""


def test_a_loop_over_numbers_has_a_counter_of_its_own() -> None:
    i = Local("i")
    fn = f(ForEach(i, Count(num(0), read("n"), num(1)), (
        If(less(read("i"), num(3)), (Continue(),)), Break())), result=UNIT, i=I32)
    assert text(fn) == """\
body f
  locals i: i32, _t1: i32, _n3: i32, _less3: bool, _t4: i32, _t6: bool
  bb0:
    #1 _t1 = #1 read n
    #3 _n3 = #0 0:i32
    goto bb3
  bb1:
    #3 i = read _n3
    #4 _t4 = #4 read i
    _t6 = #6 lt(read _t4, #5 3:i32):bool
    #7 branch read _t6 ? bb5 : bb6
  bb2:
    return
  bb3:
    _less3 = lt(read _n3, read _t1):bool
    #3 branch read _less3 ? bb1 : bb2
  bb4:
    _n3 = add(read _n3, #2 1:i32):i32
    goto bb3
  bb5:
    #8 goto bb4
  bb6:
    goto bb7
  bb7:
    #9 goto bb2
"""


def test_a_loop_by_a_computed_step_finds_out_which_way_it_goes() -> None:
    """It ends where the next number does not fit the type."""
    fn = f(ForEach(Local("i"), Count(num(9), num(0), read("n")), ()), result=UNIT, i=I32)
    assert text(fn) == """\
body f
  locals i: i32, _t2: i32, _n3: i32, _zero3: bool, _up3: bool, _less3: bool, _more3: bool
  bb0:
    #2 _t2 = #2 read n
    _zero3 = eq(read _t2, 0:i32):bool
    #3 branch read _zero3 ? bb8 : bb3
  bb1:
    #3 i = read _n3
    goto bb5
  bb2:
    return
  bb3:
    #3 _n3 = #0 9:i32
    goto bb4
  bb4:
    _up3 = gt(read _t2, 0:i32):bool
    #3 branch read _up3 ? bb6 : bb7
  bb5:
    invoke _n3 = add[overflow](read _n3, read _t2):i32, ok -> bb4, thrown _past3 -> bb2
  bb6:
    _less3 = lt(read _n3, #1 0:i32):bool
    #3 branch read _less3 ? bb1 : bb2
  bb7:
    _more3 = gt(read _n3, #1 0:i32):bool
    #3 branch read _more3 ? bb1 : bb2
  bb8:
    fail _e
"""


@pytest.mark.parametrize("step, compares, goes_on", [
    (1, "_less3 = lt(", "_n3 = add(read _n3, #2 1:i32):i32"),
    (-1, "_more3 = gt(", "_n3 = add(read _n3, #2 -1:i32):i32"),
    (3, "_less3 = lt(", "invoke _n3 = add[overflow](read _n3, #2 3:i32):i32, ok -> "),
    (-3, "_more3 = gt(", "invoke _n3 = add[overflow](read _n3, #2 -3:i32):i32, ok -> "),
])
def test_a_written_step_says_which_way_a_loop_goes(step: int, compares: str, goes_on: str) -> None:
    found = text(f(ForEach(Local("i"), Count(num(9), num(0), num(step)), ()), result=UNIT, i=I32))
    assert compares in found and goes_on in found
    assert ("invoke" in found) == (step not in (1, -1))
    assert ("lt(" in found) != ("gt(" in found)


def test_the_end_of_one_loop_is_no_error_of_the_next() -> None:
    def loop(step: Value) -> ForEach:
        return ForEach(Local("i"), Count(num(0), num(9), step), ())
    found = text(f(loop(num(2)), loop(read("n")), result=UNIT, i=I32))
    assert re.findall(r"thrown (\w+)", found) == ["_past3", "_past7"]
    assert "fail _e\n" in found


def test_a_break_leaves_the_loop_it_stands_in() -> None:
    always = Literal(True, BOOL)
    fn = f(While(always, (While(always, (Break(),)), Continue())), result=UNIT)
    assert text(fn) == """\
body f
  bb0:
    goto bb1
  bb1:
    goto bb2
  bb2:
    goto bb3
  bb3:
    goto bb4
  bb4:
    #4 goto bb5
  bb5:
    #5 goto bb1
"""
