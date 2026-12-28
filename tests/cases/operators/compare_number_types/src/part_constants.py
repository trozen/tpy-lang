# A constant beside a number takes the number's type where that has its value,
# else it keeps its own: the first of int32, int64 and int, or float.
from typing import Final

from tpy import float32, int16, int32, int64, uint8, uint16, uint32, uint64

LIMIT: Final = 300
TOP: Final[uint32] = 4294967295


def ints(b: uint8, i: int32, n: int64, w: uint64, z: int) -> None:
    print("uint8", b < 200, 200 > b, b < 300, 300 > b, b > -1, -1 < b)  # tpyc: settled(200: uint8 & uint8) settled(300: int32 & int32)
    print("int32", i < 7, i < 3000000000, 3000000000 == i)  # tpyc: settled(7: int32) settled(3000000000: int64 & int64)
    print("int64", n == 9007199254740993, n < 7)  # tpyc: settled(9007199254740993: int64) settled(7: int64)
    print("uint64", w < 18446744073709551616, w == 7)  # tpyc: settled(18446744073709551616: int) settled(7: uint64)
    print("int", z == 9007199254740993, 7 < z)  # tpyc: settled(9007199254740993: int) settled(7: int)
    print("final", b < LIMIT, LIMIT > b)  # tpyc: ok


# int64 has every uint32 and int32 every uint16, so the constant's own type
# does; the constant -1 alone, an int32, does not have every uint32.
def negatives(h: uint16, u: uint32) -> None:
    print("negative", h > -1, -1 < h, u > -3000000000, -3000000000 < u)  # tpyc: ok


# A Final compares by its type, so one declared uint32 compares with a uint32.
def final(u: uint32, n: int64) -> None:
    print("final type", u == TOP, n < TOP, u in (TOP, 3))  # tpyc: ok


def floats(i: int32, y: float32, x: float, b: bool) -> None:
    print("float", 1 < x, x == 9007199254740992)  # tpyc: settled(1: float) settled(9007199254740992: float)
    print("float32", 1 < y, y < 0.5, y < 0.1, 0.1 > y)  # tpyc: settled(1: float32) settled(0.5: float32) settled(0.1: float & float)
    print("int32 float", i < 0.5, 2.0 == i)  # tpyc: settled(0.5: float) settled(2.0: float)
    print("bool", b == 1, b < 0.5)  # tpyc: settled(1: int32) settled(0.5: float)


# Two constants compare by value.
def constants() -> None:
    print("constants", 1 < 2.5, 2**53 == 2.0**53, 1 < 2, 0.5 < 1)  # tpyc: ok


def optional(o: int32 | None, h: int16 | None) -> None:
    print("optional", o == 1, 1 == o, o != 2, h == 7)  # tpyc: ok


def main() -> None:
    ints(255, -1, 9007199254740993, 2**64 - 1, 9007199254740993)
    ints(7, 7, 7, 7, 7)
    negatives(0, 0)
    negatives(65535, 4294967295)
    final(4294967295, -1)
    final(3, 4294967295)
    floats(2, 0.25, 9007199254740992.0, True)
    floats(-1, 0.5, 0.5, False)
    constants()
    optional(1, 7)
    optional(None, None)
