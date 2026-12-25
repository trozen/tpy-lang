# Literals a call analyzes more than once (an overload probe and its winner, a
# generic call's lambda, a pack built per layout): the last analysis stands.
from typing import Callable, Final, TypedDict, Unpack, cast
from tpy import int8, int32, int64, dispatch, copy


class TD(TypedDict):
    a: int64
    b: int8


def total[T](*xs: T, k: int64 = 5) -> int64:
    return k + len(xs)


def outer[U](x: U) -> U:
    return x


def kw[T](x: T, **k: Unpack[TD]) -> T:
    return x


@dispatch
def num(a: int32) -> int32:
    return a


@dispatch
def num(a: str) -> int32:
    return 0


@dispatch
def pick(a: int64, s: str) -> int64:
    return a


@dispatch
def pick(a: int64, s: bytes) -> int64:
    return a


@dispatch
def pair(t: list[int64], s: str) -> int64:
    return t[0] + t[1]


@dispatch
def pair(t: list[int64], s: bytes) -> int64:
    return t[0] + t[1]


def apply[T, U](x: T, h: Callable[[T], U]) -> U:
    return h(x)


def packs() -> None:
    # a pack and a TypedDict construction inside a generic call's argument
    print("l_pack", outer(total(1, 2, k=3)), total(4, 6))  # tpyc: settled(1: int32) settled(2: int32) settled(3: int64) settled(4: int32) settled(6: int32)
    print("l_kwargs", outer(kw(20, a=21, b=22)))  # tpyc: settled(20: int32) settled(21: int64) settled(22: int8)
    # the same inside an overloaded call's argument
    print("l_pack_ov", pick(total(30, 31), b"s"), pick(kw(32, a=33, b=34), "s"))  # tpyc: settled(30: int32) settled(31: int32) settled(32: int32) settled(33: int64) settled(34: int8)


def intrinsics(c: bool) -> None:
    # a select under cast, and a list under copy, inside an overloaded call
    print("l_cast_ov", num(cast(int32, 109 if c else 119)))  # tpyc: settled(109: int32) settled(119: int32)
    print("l_copy_ov", pair(copy([40, 41]), b"s"))  # tpyc: settled(40: int64) settled(41: int64)
    # a cast at a declared slot, an augmented assignment, a list element
    y: int64 = cast(int64, 8)  # tpyc: settled(8: int64)
    y += cast(int64, 9)  # tpyc: settled(9: int64)
    xs: list[int64] = [cast(int64, 16)]  # tpyc: settled(16: int64)
    # a folded constant under a cast enters the cast's slot whole
    w: int64 = cast(int64, -5) + cast(int64, 3 + 4)
    v = cast(int64, -6)
    print("l_cast", y, xs[0], w, v)


def reads(a: int8) -> None:
    # a tuple literal read at its element slots
    ts: list[tuple[int64, int8]] = [(23, a)]  # tpyc: settled(23: int64)
    # a str local read by a nested body and by its own
    s = "abc"

    def inner() -> int:
        return len(s)
    print("l_reads", ts[0][0], inner() + len(s), sum(len(s) for _ in range(2)))


def tally(*xs: int64) -> int64:
    return sum(xs)


class Limits:
    # the holder of a class constant's initializer is its field, outside the
    # tree: its record stands beside the lambdas'
    LOW: Final[int64] = 20  # tpyc: settled(20: int64)


def lambdas(xs: list[int64], bs: list[int8]) -> None:
    # a chained comparison in a lambda builds one comparison per link
    print("l_filter", list(filter(lambda q: 5 < q < 10, xs)))  # tpyc: settled(5: int64) settled(10: int64)
    print("l_map", list(map(lambda q: 11 <= q <= 12, bs)))  # tpyc: settled(11: int8) settled(12: int8)
    print("l_generic", apply(bs[0], lambda q: 13 < q < 14))  # tpyc: settled(13: int8) settled(14: int8)
    # a `*args` call in a lambda builds a pack
    print("l_key", sorted(xs, key=lambda q: tally(17, q)))  # tpyc: settled(17: int64)
    # the nearest shape: the same comparison outside a lambda
    print("l_plain", [q for q in xs if 18 < q < 19], Limits.LOW)  # tpyc: settled(18: int64) settled(19: int64)


def main() -> None:
    packs()
    intrinsics(True)
    reads(7)
    lambdas([3, 6, 9], [11, 13])
