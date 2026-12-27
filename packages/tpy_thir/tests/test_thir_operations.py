"""What holds for every operation."""

from __future__ import annotations

from dataclasses import replace

from thir_samples import ARRAY, I32, PICK, call, num, op, read, text

from tpy_thir import ClassType, Construct, Count, checks_overflow, known_step, operands


def test_operands_run_as_they_stand_or_as_the_call_says() -> None:
    a, b = text("a"), num(1)
    both = call(PICK.id, a, b)
    assert operands(both) == operands(replace(both, order=(0, 1))) == (a, b)
    assert operands(replace(both, order=(1, 0))) == (b, a)
    assert operands(op("sub", num(1), num(2))) == (num(1), num(2))
    assert operands(Construct(ClassType(ARRAY, (I32, 2)), (num(1), num(2)))) == (num(1), num(2))


def test_a_step_that_is_written_as_a_number_is_known() -> None:
    for step in (1, -1, 7, -2147483648):
        assert known_step(Count(num(0), num(9), num(step))) == step
    # Whether a step is 0 is found out as for any other that is computed.
    for unknown in (num(0), read("n"), op("neg", num(1))):
        assert known_step(Count(num(0), num(9), unknown)) is None


def test_only_by_one_a_loop_cannot_pass_its_type() -> None:
    for step, checked in ((num(1), False), (num(-1), False), (num(2), True), (num(-7), True),
                          (num(0), True), (read("n"), True)):
        assert checks_overflow(Count(num(0), num(9), step)) is checked
