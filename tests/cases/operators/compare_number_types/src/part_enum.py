# An IntEnum compares as its integer type: with a wider integer, a float, a
# bool, a constant and a member of another IntEnum.
from enum import Enum, IntEnum

from tpy import int8, int32, int64, uint8


class Level(IntEnum):
    LOW = -1
    HIGH = 2


class Step(IntEnum):
    ONE = -1
    TWO = 2


class Small(int8, Enum):
    ONE = -1


def numbers(e: Level, i: int32, n: int64, b: uint8, x: float, t: bool) -> None:
    print("integers", e < i, i > e, e == n, n != e, e < b, b > e)  # tpyc: ok
    print("float", e < x, x > e, e == x, x == e)  # tpyc: ok
    print("bool", e == t, t > e)  # tpyc: ok
    print("constants", e == 1, e < 1.5, 3000000000 > e, -0.5 < e)  # tpyc: ok


def enums(e: Level, g: Step, s: Small) -> None:
    print("another IntEnum", e == g, e < g, g >= e, e != g)  # tpyc: ok
    print("another width", s == e, e == s, s < e, e > s)  # tpyc: ok


def same_class(e: Level, f: Level) -> None:
    print("same", e == f, e < f, (e, 1) == (f, 1), e in [f])  # tpyc: ok


def optional(e: Level, h: int32 | None) -> None:
    print("optional number", e == h, h == e, e != h)  # tpyc: ok


def narrowed(o: Level | None, i: int32, x: float, t: bool, g: Step) -> None:
    if o is not None:
        print("narrowed", o == i, o == x, x > o, o == t, o == g)  # tpyc: ok


def main() -> None:
    numbers(Level.LOW, 2, -1, 255, 1.5, True)
    numbers(Level.HIGH, 2, 2, 2, 2.0, False)
    enums(Level.LOW, Step.ONE, Small.ONE)
    enums(Level.HIGH, Step.ONE, Small.ONE)
    same_class(Level.LOW, Level.HIGH)
    same_class(Level.LOW, Level.LOW)
    narrowed(Level.LOW, -1, -1.0, True, Step.ONE)
    narrowed(None, -1, -1.0, True, Step.ONE)
