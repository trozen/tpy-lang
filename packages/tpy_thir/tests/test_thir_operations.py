"""What holds for every operation."""

from __future__ import annotations

from dataclasses import replace

from thir_samples import ARRAY, I32, PICK, call, num, op, read, text

from tpy_thir import (
    BigInt, ClassType, Construct, Convert, Count, FixedInt, Float, always_fits, known_step,
    operands,
)


def test_operands_run_as_they_stand_or_as_the_call_says() -> None:
    a, b = text("a"), num(1)
    both = call(PICK.id, a, b)
    assert operands(both) == operands(replace(both, order=(0, 1))) == (a, b)
    assert operands(replace(both, order=(1, 0))) == (b, a)
    assert operands(op("sub", num(1), num(2))) == (num(1), num(2))
    assert operands(Convert(num(1), FixedInt(64))) == (num(1),)
    assert operands(Construct(ClassType(ARRAY, (I32, 2)), (num(1), num(2)))) == (num(1), num(2))


def test_a_step_that_is_written_as_a_number_is_known() -> None:
    for step in (1, -1, 7, -2147483648):
        assert known_step(Count(num(0), num(9), num(step))) == step
    # Whether a step is 0 is found out as for any other that is computed.
    for unknown in (num(0), read("n"), op("neg", num(1))):
        assert known_step(Count(num(0), num(9), unknown)) is None


def test_a_type_that_has_every_value_of_another() -> None:
    i8, u8, i32, u32, i64, u64 = (FixedInt(b, s) for b in (8, 32, 64) for s in (True, False))
    for t, result, fits in ((i32, i64, True), (i64, i32, False), (u8, i32, True), (u32, i32, False),
                            (u32, i64, True), (i8, u64, False), (u64, u64, True), (i32, i32, True),
                            (i8, BigInt(), True), (u64, BigInt(), True), (BigInt(), u64, False),
                            (BigInt(), BigInt(), True), (Float(), BigInt(), False),
                            (i64, Float(), True), (u64, Float(32), True), (BigInt(), Float(), False),
                            (Float(32), Float(), True), (Float(), Float(32), False),
                            (Float(), Float(), True), (Float(), i64, False)):
        assert always_fits(t, result) is fits
