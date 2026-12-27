"""What holds for every operation, whatever types the program gives it: the order in
which its operands run, which kind of result it has, and which checks it can have."""

from __future__ import annotations

from collections.abc import Sequence

from ..model.nodes import Call, Check, Construct, Count, Literal, Op, Operation as O, Value
from ..model.types import INTEGERS, NUMBERS, Bool, Char, FixedInt, Type

UNARY = (O.NEG, O.INVERT, O.NOT)
_COMPARISONS = (O.EQ, O.NE, O.LT, O.LE, O.GT, O.GE)
_ON_BITS = (O.BITAND, O.BITOR, O.BITXOR, O.SHL, O.SHR, O.INVERT)


def operands(v: Op | Call | Construct) -> tuple[Value, ...]:
    """The operands of `v` in the order they run. All of them do, before `v` itself."""
    if isinstance(v, Call) and v.order is not None:
        return tuple(v.args[k] for k in v.order)
    return v.args


def known_step(c: Count) -> int | None:
    """The step of a loop over numbers where it is written as a number, so that nothing has
    to find out at run time which way the loop goes. None for a 0, too: such a loop goes
    nowhere, and fails as it does for a step that turns out to be 0."""
    if isinstance(c.step, Literal) and isinstance(c.step.value, int):
        return c.step.value or None
    return None


def checks_overflow(c: Count) -> bool:
    """Whether a loop over numbers is checked for counting past its type. By 1 or -1 it cannot:
    it stops at a number of the type."""
    return known_step(c) not in (1, -1)


def is_number(t: Type) -> bool:
    return isinstance(t, (*NUMBERS, Bool))


def can_give(op: O, operands: Sequence[Type], result: Type) -> bool:
    """A comparison, also one of two chars, gives a bool, arithmetic a number, and
    one on bits a whole one. Which number type it is, the program says."""
    if op is O.NOT:
        return result == Bool() and all(t == Bool() for t in operands)
    if op in _COMPARISONS:
        return result == Bool() and (all(map(is_number, operands))
                                     or all(t == Char() for t in operands))
    if op in _ON_BITS:
        return isinstance(result, INTEGERS) and all(
            isinstance(t, (*INTEGERS, Bool)) for t in operands)
    return isinstance(result, NUMBERS) and all(map(is_number, operands))


def checks_of(op: O, result: Type) -> frozenset[Check]:
    """The checks an operation with this result can have at all."""
    found = set()
    if (op in (O.ADD, O.SUB, O.MUL, O.NEG, O.POW, O.FLOORDIV, O.SHL)
            and isinstance(result, FixedInt)):
        found.add(Check.OVERFLOW)
    if op in (O.FLOORDIV, O.TRUEDIV, O.MOD):
        found.add(Check.ZERO_DIVISION)
    if op in (O.SHL, O.SHR, O.POW) and isinstance(result, INTEGERS):
        found.add(Check.RANGE)
    return frozenset(found)
