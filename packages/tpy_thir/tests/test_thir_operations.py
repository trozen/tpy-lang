"""What holds for every operation."""

from __future__ import annotations

from dataclasses import replace

from thir_samples import ARRAY, I32, PICK, call, num, op, text

from tpy_thir import ClassType, Construct, operands


def test_operands_run_as_they_stand_or_as_the_call_says() -> None:
    a, b = text("a"), num(1)
    both = call(PICK.id, a, b)
    assert operands(both) == operands(replace(both, order=(0, 1))) == (a, b)
    assert operands(replace(both, order=(1, 0))) == (b, a)
    assert operands(op("sub", num(1), num(2))) == (num(1), num(2))
    assert operands(Construct(ClassType(ARRAY, (I32, 2)), (num(1), num(2)))) == (num(1), num(2))
