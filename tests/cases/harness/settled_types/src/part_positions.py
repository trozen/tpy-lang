# Positions with no slot (an index, a slice bound, a printed or tested value,
# an expression statement) and positions the old lowering builds differently
# by design (equal select arms, a unary operand, an enum value, a container
# boxed into Any, a walrus value): each pinned.
from enum import IntEnum
from typing import Any
from tpy import int8, int64


class Color(IntEnum):
    RED = 1


def take_any(a: Any) -> int:
    return 1


def positions(t: tuple[int8, int64], xs: list[int8], c: bool, n: int8) -> None:
    # constant tuple index; slice bounds
    print("p_index", t[0], xs[1:3])  # tpyc: settled(0: int32) settled(1: int32) settled(3: int32)
    # an f-string value
    print("p_fstr", f"{11}")  # tpyc: settled(11: int32)
    a = not 12  # tpyc: settled(12: int32)
    if 13:  # tpyc: settled(13: int32)
        print("p_test", a)
    # an and/or arm joins the other operand's type; equal-literal arms keep theirs
    v: int8 = n or 14  # tpyc: settled(14: int8)
    w = 15 if c else 15  # tpyc: settled(15: int32)
    print("p_arms", v, w, Color(1) == Color.RED, -n)  # tpyc: settled(1: int32)
    # a tuple and a container boxed into Any keep their own types
    print("p_any", take_any((16, 17.5)))  # tpyc: settled(16: int32) settled(17.5: float)
    q: Any = [18, 19]  # tpyc: settled(18: int32) settled(19: int32)
    r = [0] * 3  # tpyc: settled(0: int32) settled(3: int32)
    print("p_repeat", len(r), take_any(q))
    # the walrus value
    if (y := 20) > 1:  # tpyc: settled(20: int32) settled(1: int32)
        print("p_walrus", y)
    23  # tpyc: settled(23: int32)


def main() -> None:
    positions((1, 2), [1, 2, 3], True, 4)
