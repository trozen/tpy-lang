"""What holds for every operation, whatever types the program gives it: the order in
which its operands run, which kind of result it has, and which checks it can have."""

from __future__ import annotations

from collections.abc import Sequence

from ..model.nodes import (
    Block, Borrow, Call, Check, Construct, Convert, Copy, Count, Field, Literal, Local, Move, Op,
    Operation as O, Place, Pointee, Read, Store, Value,
)
from ..model.types import INTEGERS, NUMBERS, BigInt, Bool, Char, FixedInt, Float, Type

UNARY = (O.NEG, O.INVERT, O.NOT)
_COMPARISONS = (O.EQ, O.NE, O.LT, O.LE, O.GT, O.GE)
_ON_BITS = (O.BITAND, O.BITOR, O.BITXOR, O.SHL, O.SHR, O.INVERT)


def values_in(p: Place) -> tuple[Value, ...]:
    """The value by which a place is found, if there is one: the call in `p.next().n`. It runs
    before the place is read, and in a store after the value that is stored."""
    while isinstance(p, Field):
        p = p.place
    return (p.value,) if isinstance(p, Pointee) else ()


def new_object(v: Value) -> Store | None:
    """Where `v` is a new object that is lent, `block { h = P(1); => borrow h }`, the store
    that makes it. Such an object has no name in the source."""
    if (isinstance(v, Block) and len(v.body) == 1 and isinstance(v.value, Borrow)
            and isinstance(v.value.place, Local)):
        s = v.body[0]
        if isinstance(s, Store) and s.place == v.value.place:
            return s
    return None


def in_new_object(p: Place) -> bool:
    """Whether it is a field of an object without a name, or of a part of one."""
    inside = isinstance(p, Field)
    while isinstance(p, Field):
        p = p.place
    return inside and isinstance(p, Pointee) and new_object(p.value) is not None


def operands(v: Op | Convert | Call | Construct | Copy | Read | Borrow | Move
             ) -> tuple[Value, ...]:
    """The operands of `v` in the order they run. All of them do, before `v` itself."""
    if isinstance(v, (Convert, Copy)):
        return (v.value,)
    if isinstance(v, (Read, Borrow, Move)):
        return values_in(v.place)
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


def is_number(t: Type) -> bool:
    return isinstance(t, (*NUMBERS, Bool))


def can_give(op: O, operands: Sequence[Type], result: Type) -> bool:
    """A comparison is one of two numbers, bools or chars of the same type and gives a bool.
    Arithmetic is done in one type, which the operands and the result have. Only `/` of two
    whole numbers of one type gives a `float`."""
    if op is O.NOT:
        return result == Bool() and all(t == Bool() for t in operands)
    if op in _COMPARISONS:
        return (result == Bool() and len(set(operands)) == 1
                and (is_number(operands[0]) or operands[0] == Char()))
    if op in (O.SHL, O.SHR):
        return isinstance(result, INTEGERS) and all(
            isinstance(t, (*INTEGERS, Bool)) for t in operands)
    if op is O.POW:
        return isinstance(result, NUMBERS) and all(map(is_number, operands))
    if op is O.TRUEDIV:
        return len(set(operands)) == 1 and (
            isinstance(result, Float) and operands[0] == result
            or result == Float(64) and isinstance(operands[0], INTEGERS))
    return (isinstance(result, INTEGERS if op in _ON_BITS else NUMBERS)
            and all(t == result for t in operands))


def checks_of(op: O, operands: Sequence[Type], result: Type) -> frozenset[Check]:
    """The checks an operation of these types can have at all."""
    found = set()
    if (op in (O.ADD, O.SUB, O.MUL, O.NEG, O.POW, O.FLOORDIV, O.SHL)
            and isinstance(result, FixedInt)
            # Of all quotients only one by -1 can be too large.
            and (op is not O.FLOORDIV or result.signed)):
        found.add(Check.OVERFLOW)
    # No float is as large as the largest quotient of two numbers without a limit. One of
    # fixed size always has a float next to it, and floats go on to infinity.
    if op is O.TRUEDIV and any(isinstance(t, BigInt) for t in operands):
        found.add(Check.OVERFLOW)
    if op in (O.FLOORDIV, O.TRUEDIV, O.MOD):
        found.add(Check.ZERO_DIVISION)
    if op in (O.SHL, O.SHR, O.POW) and isinstance(result, INTEGERS):
        found.add(Check.RANGE)
    return frozenset(found)


def always_fits(t: Type, result: Type) -> bool:
    """Whether every number of one type can become one of another, so that nothing has to be
    checked when one is converted to the other: the same number if that is a whole one, the one
    next to it if it is a float."""
    if isinstance(result, Float):
        return isinstance(t, FixedInt) or isinstance(t, Float) and t.bits <= result.bits
    if isinstance(result, BigInt):
        return isinstance(t, INTEGERS)
    if not isinstance(t, FixedInt) or not isinstance(result, FixedInt):
        return t == result
    if t.signed and not result.signed:
        return False
    return t.bits - t.signed <= result.bits - result.signed
