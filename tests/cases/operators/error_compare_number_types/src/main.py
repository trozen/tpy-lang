# Two numbers neither of whose types has every value of the other do not
# compare: each message says why and, where one can stand, which cast to write.
from enum import IntEnum
from typing import Final, Literal

from tpy import (Fn, dispatch, float32, int8, int32, int64, readonly, uint8, uint32,
                 uint64)
from fixtures import IMPORTED

I: Final[int32] = -1
U: Final[uint32] = 4294967295
MODULE_CONSTANT: Final = I < U  # tpyc: error(/Cannot compare int32 with uint32/)

PLAIN: Final = 2
FOLDED: Final = 2 - 1


class Constants:
    TWO: Final = 2
    CLASS_CONSTANT: Final = U == I  # tpyc: error(/Cannot compare uint32 with int32/)


class Level(IntEnum):
    LOW = 1


class Held:
    n: readonly[int32]

    def __init__(self, n: int32):
        self.n = n


def signs(i: int32, u: uint32, w: uint64, n: int64, b8: int8, u8: uint8) -> None:
    print(i < u)  # tpyc: error(/Cannot compare int32 with uint32: neither type has every value of the other. Write int64\(...\) around one of them$/)
    print(w == i)  # tpyc: error(/Cannot compare uint64 with int32: .*Write int\(...\) around one of them$/)
    print(n < w)  # tpyc: error(/Cannot compare int64 with uint64: .*Write int\(...\) around one of them$/)
    print(b8 != u8)  # tpyc: error(/Cannot compare int8 with uint8: .*Write int16\(...\) around one of them$/)
    print(i < u, u > i)  # tpyc: error(/int32 with uint32/) error(/uint32 with int32/)


def floats(n: int64, z: int, x: float, i: int32, y: float32, w: uint64) -> None:
    print(n < x)  # tpyc: error(/Cannot compare int64 with float: neither type .*Write float\(...\) around the int64 \(exact only up to 2\*\*53\)$/)
    print(x == z)  # tpyc: error(/Cannot compare float with int: .*Write float\(...\) around the int \(exact only up to 2\*\*53\)$/)
    print(i < y)  # tpyc: error(/Cannot compare int32 with float32: .*Write float\(...\) around one of them$/)
    print(n < float("inf"))  # tpyc: error(/Cannot compare int64 with float: .*around the int64 \(exact only up to 2\*\*53\)$/)
    print(w < x)  # tpyc: error(/Cannot compare uint64 with float: .*around the uint64 \(exact/)
    print(n / 2 < n)  # tpyc: error(/Cannot compare float with int64: .*Write float\(...\) around the int64 \(exact/)


def constants(u: uint32, w: uint64, n: int64, z: int, y: float32, x: float) -> None:
    print(u > -1)  # tpyc: error(/Cannot compare uint32 with the constant -1: uint32 has no such value. Write int64\(...\) around the uint32$/)
    print(w > -1)  # tpyc: error(/Cannot compare uint64 with the constant -1: .*Write int\(...\) around the uint64$/)
    print(n > 0.0)  # tpyc: error(/Cannot compare int64 with the constant 0.0: float does not have every int64. Write 0$/)
    print(z < 1e9)  # tpyc: error(/Cannot compare int with the constant 1000000000.0: float does not have every int. Write 1000000000$/)
    print(n < 1e18)  # tpyc: error(/Cannot compare int64 with the constant 1e\+18: .*Write int\(1e18\)$/)
    print(0.5 > n)  # tpyc: error(/Cannot compare the constant 0.5 with int64: .*Write float\(...\) around the int64 \(exact only up to 2\*\*53\)$/)
    print(w > -1.0)  # tpyc: error(/Cannot compare uint64 with the constant -1.0: float does not have every uint64$/)
    print(y < 16777217)  # tpyc: error(/Cannot compare float32 with the constant 16777217: float32 has no such value. Write float\(...\) around the float32$/)
    print(x < 10**400)  # tpyc: error(/Cannot compare float with the constant 100000000000... \(401 digits\): float has no such value$/)
    print(9007199254740992.0 < 9007199254740993)  # tpyc: error(/Cannot compare the constant 9007199254740992.0 with the constant 9007199254740993: no number type has both$/)


# The value is known only at run time, so no cast is suggested.
def unknown(u: uint32, us: list[uint32]) -> None:
    print(u < 2**-1)  # tpyc: error(/Cannot compare uint32 with a constant of unknown value: uint32 may not have it$/)
    print(2**-1 in us)  # tpyc: error(/Cannot look for a constant of unknown value among uint32 values: uint32 may not have it$/)


# No cast is suggested where none can be written in place.
def optionals(n: int64 | None, x: float, i: int32 | None, u: uint32) -> None:
    print(n == x)  # tpyc: error(/Cannot compare int64 \| None with float: neither type has every value of the other$/)
    print(n == 1e18)  # tpyc: error(/Cannot compare int64 \| None with the constant 1e\+18: float does not have every int64$/)
    print(u == i)  # tpyc: error(/Cannot compare uint32 with int32 \| None: neither type has every value of the other$/)


def tuples(u: uint32, i: int32) -> None:
    print((u, i) == (i, i))  # tpyc: error(/Cannot compare uint32 with int32 in element 0 of the tuples: neither type has every value of the other$/)
    print((i, u) < (i, i))  # tpyc: error(/uint32 with int32 in element 1 of the tuples/)
    print((i, 1) in [(u, 1)])  # tpyc: error(/Cannot compare int32 with uint32 in element 0 of the tuples/)


# C++ takes a NaN in a tuple for equal to a bool
# (BUGS.md#tuple-order-bool-beside-float-refused).
def ordered_tuples(t: bool, x: float, y: float32, bs: list[bool], v: tuple[bool, int32]) -> None:
    print((t, 1) >= (x, 1))  # tpyc: error(/Cannot order bool with float in element 0 of the tuples: the answer would differ from Python's for a NaN. Write float\(...\) for the bool$/)
    print((1, y) < (1, t))  # tpyc: error(/Cannot order float32 with bool in element 1 of the tuples: /)
    print(v <= (x, 1))  # tpyc: error(/Cannot order bool with float in element 0 of the tuples: /)
    print((bs[0], 1) > (x, 1))  # tpyc: error(/Cannot order bool with float in element 0 of the tuples: /)


# The elements are named, not the tuples around them.
def optional_tuples(t: tuple[uint32, int32] | None, i: int32, n: tuple[int32, uint32],
                    ts: list[tuple[int32, int32] | None]) -> None:
    print(t == (i, 1))  # tpyc: error(/Cannot compare uint32 with int32 in element 0 of the tuples: neither type has every value of the other$/)
    print(t == (-1, 1))  # tpyc: error(/Cannot compare uint32 with the constant -1 in element 0 of the tuples: uint32 has no such value$/)
    print(n in ts)  # tpyc: error(/Cannot look for uint32 among int32 values in element 1 of the tuples: neither type has every value of the other$/)


def readonlys(h: Held, i: readonly[int32], u: uint32, ru: readonly[uint32]) -> None:
    print(h.n < u)  # tpyc: error(/Cannot compare int32 with uint32: .*around one of them$/)
    print(ru < i)  # tpyc: error(/Cannot compare uint32 with int32: .*around one of them$/)


# A name bound to a constant is a variable, of the constant's own type.
def names(u: uint32, one: Literal[1]) -> None:
    print(one < u)  # tpyc: error(/Cannot compare int32 with uint32: .*around one of them$/)
    k = 0
    while k < u:  # tpyc: error(/Cannot compare int32 with uint32/)
        k += 1
    print(u == (c := 2))  # the walrus itself compares as its constant
    print(u == c)  # tpyc: error(/Cannot compare uint32 with int32/)
    for j in range(10):
        print(j < u)  # tpyc: error(/Cannot compare int32 with uint32/)


# A Final is no constant here: it has the type it was declared or inferred with.
def finals(u: uint32) -> None:
    print(u == PLAIN)  # tpyc: error(/Cannot compare uint32 with int32: .*Write int64\(...\) around one of them$/)
    print(FOLDED < u)  # tpyc: error(/Cannot compare int32 with uint32/)
    print(u == Constants.TWO)  # tpyc: error(/Cannot compare uint32 with int32/)
    print(u == IMPORTED)  # tpyc: error(/Cannot compare uint32 with int32/)
    print(u in [PLAIN, 3])  # tpyc: error(/Cannot compare uint32 with int32/)
    print(u in (PLAIN, 3))  # tpyc: error(/Cannot compare int32 with uint32/)


# The constants a loop runs over are not the variable's.
def loops(u: uint32) -> None:
    for i in [1, -1]:
        print(i == u)  # tpyc: error(/Cannot compare int32 with uint32/)
        # A cast around `i` would be lost here (BUGS.md#tuple-literal-needle-constant-cast-dropped).
        print(i in (u,))  # tpyc: error(/Cannot compare uint32 with int32: .*around the uint32$/)
        print(u in (5, -i))  # tpyc: error(/Cannot compare int32 with uint32: .*around the uint32$/)
        print(i in [u])  # tpyc: error(/Cannot compare int32 with uint32: .*around the int32$/)
        print((i, 1) == (u, 1))  # tpyc: error(/Cannot compare int32 with uint32 in element 0 of the tuples/)
        print(u in [i, 2])  # tpyc: error(/Cannot compare uint32 with int32/)
        print(-i < u)  # tpyc: error(/Cannot compare int32 with uint32/)
    for t in [(1, 1), (-1, 1)]:
        print(t == (u, 1))  # tpyc: error(/Cannot compare int32 with uint32 in element 0 of the tuples/)
        print(t in [(u, 1)])  # tpyc: error(/Cannot compare int32 with uint32 in element 0 of the tuples/)
    print([i in (u,) for i in [1, -1]])  # tpyc: error(/Cannot compare uint32 with int32: .*around the uint32$/)


# A choice between two constants is an int32, as a variable set to it is.
def chosen(u: uint32, c: bool) -> None:
    print(u > (0 if c else 1))  # tpyc: error(/Cannot compare uint32 with int32/)
    print(u == (1 if c else 1))  # tpyc: error(/Cannot compare uint32 with int32/)


def sized(u: uint32, w: uint64, xs: list[int32]) -> None:
    print(u < len(xs))  # tpyc: error(/Cannot compare uint32 with int32: .*Write int64\(...\) around one of them$/)
    print(len(xs) == w)  # tpyc: error(/Cannot compare int32 with uint64/)


def sequences(i: int32, us: list[uint32], ns: list[int64], x: float, ys: list[float32], u: uint32) -> None:
    print(i in us)  # tpyc: error(/Cannot look for int32 among uint32 values: neither type has every value of the other. Write int64\(...\) around the int32$/)
    print(i in ys)  # tpyc: error(/Cannot look for int32 among float32 values: .*Write float\(...\) around the int32$/)
    print(x in ns)  # tpyc: error(/Cannot look for float among int64 values: neither type has every value of the other$/)
    print(-1 in us)  # tpyc: error(/Cannot look for the constant -1 among uint32 values: uint32 has no such value. Write int64\(-1\)$/)
    print(u in range(10))  # tpyc: error(/Cannot look for uint32 among int32 values: .*Write int64\(...\) around the uint32$/)
    print(i in (u, 1))  # tpyc: error(/Cannot compare uint32 with int32: .*around one of them$/)
    print(u in [-1, 2])  # tpyc: error(/Cannot compare uint32 with the constant -1: .*Write int64\(...\) around the uint32$/)
    print((i, i) in [(u, i) for u in us])  # tpyc: error(/Cannot look for int32 among uint32 values in element 0 of the tuples/)


# `Write 0` would leave the other constants refused.
def several(n: int64) -> None:
    print(n in [0.0, 1.0])  # tpyc: error(/Cannot compare int64 with the constant 0.0: float does not have every int64$/)
    print(n in (0.0, 1.0))  # tpyc: error(/Cannot compare the constant 0.0 with int64: float does not have every int64$/)
    print(n in [0.0])  # tpyc: error(/Cannot compare int64 with the constant 0.0: .*Write 0$/)


def constant_needles(ys: list[float32], v: dict[str, float32], ws: list[uint64]) -> None:
    print(16777217 in ys)  # tpyc: error(/Cannot look for the constant 16777217 among float32 values: float32 has no such value. Write float\(16777217\)$/)
    print(16777217 in v.values())  # tpyc: error(/Cannot look for the constant 16777217 among float32 values: float32 has no such value$/)
    print(1.0 in ws)  # tpyc: error(/Cannot look for the constant 1.0 among uint64 values: float does not have every uint64. Write 1$/)


class Bits(list[bool]):
    pass


# An element of a list[bool] is no plain bool in C++
# (BUGS.md#number-compare-accepted-not-built).
def list_bits(bs: list[bool], n: int, first: bool, own: Bits) -> None:
    print(bs[0] in (n, 2))  # tpyc: error(/Cannot compare int with bool: an element of a list\[bool\] there does not compare with int. Write bool\(...\) around the element$/)
    print(n in (bs[0], 2))  # tpyc: error(/Cannot compare bool with int: an element of a list\[bool\] there/)
    print(n in (bs.__getitem__(0),))  # tpyc: error(/an element of a list\[bool\] there/)
    print(own[0] in (n, 2))  # tpyc: error(/an element of a list\[bool\] there/)
    grown = []
    grown.append(first)
    print(grown[0] in (n, 2))  # tpyc: error(/an element of a list\[bool\] there/)
    print((bs[0] if first else bs[1]) in (n, 2))  # tpyc: error(/an element of a list\[bool\] there/)


@dispatch
def apply(f: Fn[[int32], bool], s: str) -> bool:
    return f(1)


@dispatch
def apply(f: Fn[[int32], bool], s: int32) -> bool:
    return f(2)


# The body is analyzed once per variant, and refused once.
def in_lambda(u: uint32) -> None:
    print(apply(lambda n: n < u, "a"))  # tpyc: error(/Cannot compare int32 with uint32/)


def keys(i: int32, u: uint32, us: set[uint32], ys: set[float32], d: dict[uint32, str], v: dict[str, uint32]) -> None:
    print(i in us)  # tpyc: error(/Cannot look for int32 among uint32 values: .*Write int64\(...\) around the int32$/)
    print(i in ys)  # tpyc: error(/Cannot look for int32 among float32 values: .*Write float32\(...\) around the int32 \(exact only up to 2\*\*24\)$/)
    print(i in {u: 1})  # tpyc: error(/Cannot compare int32 with uint32|Cannot look for int32 among uint32/)
    print(i in d)  # tpyc: error(/Cannot look for int32 among uint32 values/)
    print(i in d.keys())  # tpyc: error(/Cannot look for int32 among uint32 values/)
    print(i in v.values())  # tpyc: error(/Cannot look for int32 among uint32 values/)


# An IntEnum operand compares as its number; one inside a container or an
# Optional does not (BUGS.md#int-enum-inside-container-compare-refused).
def enums(e: Level, u: uint32, o: Level | None, x: float, xs: list[int32], es: list[Level]) -> None:
    print(e < u)  # tpyc: error(/Cannot compare Level with uint32: neither type has every value of the other$/)
    print(o == x)  # tpyc: error(/Cannot compare Level \| None with float: an IntEnum there does not compare as its number$/)
    print(o == 1)  # tpyc: error(/Cannot compare Level \| None with the constant 1: an IntEnum there/)
    print(e in xs)  # tpyc: error(/Cannot look for Level among int32 values: an IntEnum there does not compare as its number$/)
    print(e in (1, 2))  # tpyc: error(/Cannot compare the constant 1 with Level: an IntEnum there/)
    print(1 in es)  # tpyc: error(/Cannot look for the constant 1 among Level values: an IntEnum there/)
    print((e, 1) == (1, 1))  # tpyc: error(/Cannot compare Level with the constant 1 in element 0 of the tuples: an IntEnum there/)


def main() -> None:
    pass


main()
