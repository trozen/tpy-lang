# From one number type to another, by the program or where another type is due.
from tpy import *


def narrowed(n: int64, x: uint64):
    print(int32(n))
    print(uint8(n))
    print(int64(x))
    print(uint64(n))


def widened(n: int32, x: uint8):
    # It always fits: nothing is checked.
    print(int64(n))
    print(int32(x))
    print(int64(x) + n)


def without_fraction(x: float):
    print(int32(x))
    print(int64(x))
    print(int32(-x))
    print(int64(1e15))


def to_floats(n: int32, m: int64):
    print(float(n))
    print(float(m))
    single = float32(0.5)
    print(float(single))
    print(float(3))


def nothing_to_do(n: int32) -> int32:
    return int32(n)


def takes(x: int64) -> int64:
    return x


def where_due(n: int32) -> float:
    print(takes(n))
    wide: int64 = n
    wide = n + 1
    print(wide)
    x: float = 3.0
    x = x + n
    return x


def by_step(x: int64) -> uint8:
    # First the sum, then the check: 250 + 10 - 5 is one of a uint8 only as a whole.
    return x + 10 - 5


def conversions():
    narrowed(200, 9223372036854775807)
    widened(-5, 255)
    without_fraction(2.75)
    to_floats(4, 9007199254740993)
    print(nothing_to_do(6))
    print(where_due(7))
    print(by_step(250))
