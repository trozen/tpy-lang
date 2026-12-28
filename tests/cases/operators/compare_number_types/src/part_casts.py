# The casts the refusals of error_compare_number_types say to write: each
# compiles in its place and gives CPython's answer for the bare comparison.
from enum import IntEnum

from tpy import float32, int32, int64, uint32, uint64


class Level(IntEnum):
    LOW = 1


def ints(i: int32, u: uint32, w: uint64, xs: list[int32]) -> None:
    print("one side", int64(i) < u, i < int64(u), int(i) == w, i == int(w))  # tpyc: ok
    print("constant", int64(u) > -1, -1 < int64(u), int(w) > -1)  # tpyc: ok
    print("len", int64(u) < len(xs), u < int64(len(xs)), int(len(xs)) == w)  # tpyc: ok


# Exact only while the integer is within 2**53 (2**24 for float32).
def floats(i: int32, n: int64, z: int, w: uint64, x: float, y: float32) -> None:
    print("around the integer", float(n) < x, x < float(z), float(w) > x)  # tpyc: ok
    print("float32", float(i) < y, i < float(y), y == float(i))  # tpyc: ok
    print("constants", float(n) < 0.5, float(y) < 16777217, float(n) < float("inf"))  # tpyc: ok
    print("division", n / 2 < float(n))  # tpyc: ok


# A whole float constant is written as the integer it is.
def whole(n: int64, z: int, w: uint64) -> None:
    print("whole", n > 0, n < 1000000000, n < int(1e18), z < int(1e300), int(w) > -1)  # tpyc: ok


def lookups(i: int32, u: uint32, n: int64, us: list[uint32], ys: list[float32],
            xs: list[float]) -> None:
    print("list", int64(i) in us, int64(-1) in us, float(i) in ys, float(n) in xs)  # tpyc: ok
    print("written", int64(u) in (-1, 2), int64(u) in [-1, 2], int64(u) in {-1, 2})  # tpyc: ok
    print("range", int64(u) in range(10), any(int64(u) == k for k in range(10)))  # tpyc: ok


def keys(i: int32, n: int64, us: set[uint32], d: dict[uint32, uint32], xs: set[float],
         ys: set[float32], v: dict[int32, float32]) -> None:
    print("set", int64(i) in us, float(n) in xs, float32(i) in ys)  # tpyc: ok
    print("dict", int64(i) in d, int64(i) in d.keys(), int64(i) in d.values(), float32(i) in v.values())  # tpyc: ok


def enums(e: Level, o: Level | None, u: uint32, xs: list[int32]) -> None:
    print("enum", e < int64(u), e.value in xs, e.value in (1, 2), e.value in range(3))  # tpyc: ok
    if o is not None:
        print("narrowed", o == 1, o < int64(u))  # tpyc: ok


# `k: uint32 = 0` instead of a cast in the loop head.
def counter(u: uint32) -> uint32:
    k: uint32 = 0
    while k < u:  # tpyc: ok
        k += 1
    return k


def tuples(a: tuple[int32, int32], b: tuple[uint32, int32]) -> None:
    print("tuple", (int64(a[0]), a[1]) == b)  # tpyc: ok


def main() -> None:
    ints(-1, 4294967295, 2**64 - 1, [1])
    ints(1, 1, 1, [1])
    floats(-1, -1, -1, 1, 0.5, -1.0)
    floats(2, 2, 2, 2, 2.0, 0.5)
    whole(-1, -1, 0)
    lookups(-1, 4294967295, -1, [4294967295], [-1.0], [-1.0])
    lookups(5, 2, 5, [5], [1.0], [1.0])
    keys(-1, -1, {4294967295}, {4294967295: 4294967295}, {-1.0}, {-1.0}, {1: -1.0})
    keys(5, 5, {5}, {5: 5}, {1.0}, {1.0}, {1: 1.0})
    enums(Level.LOW, Level.LOW, 4294967295, [1])
    print("counter", counter(5))
    tuples((-1, 1), (4294967295, 1))
