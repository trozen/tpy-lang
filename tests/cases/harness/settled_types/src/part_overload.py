# An overload candidate that loses records nothing the winner does not write
# over: each literal settles to the type the winner gives it.
from typing import Sized
from tpy import int8, int32, int64, dispatch


class Node:
    def __init__(self, v: int32) -> None:
        self.v = v


@dispatch
def pick(x: int8, tag: str) -> int64:
    return 1


@dispatch
def pick(x: int64, tag: bytes) -> int64:
    return x


@dispatch
def size(x: Sized, tag: int32) -> int8:
    return 1


@dispatch
def size[T](x: list[T], tag: str) -> T:
    return x[0]


# `size` declared in the other order
@dispatch
def rsize[T](x: list[T], tag: str) -> T:
    return x[0]


@dispatch
def rsize(x: Sized, tag: int32) -> int8:
    return 1


@dispatch
def keys(x: Sized, tag: int32) -> int8:
    return 1


@dispatch
def keys[T](x: dict[T, int8], tag: str) -> T:
    for k in x:
        return k
    raise ValueError("empty")


def last[T](*xs: T) -> int32:
    return len(xs)


def bump(*ns: Node) -> int32:
    for n in ns:
        n.v += 1
    return len(ns)


@dispatch
def count(n: int32, tag: str) -> int32:
    return n


@dispatch
def count(n: int32, tag: bytes) -> int32:
    return n


def winners(c: bool, n: int32) -> None:
    # the winner's parameter differs from the loser's
    print("o_arms", pick(15 if c else 16, b"s"))  # tpyc: settled(15: int64) settled(16: int64)
    print("o_lit", pick(17, b"s"))  # tpyc: settled(17: int64)
    # the generic loser hints int8; the protocol winner has no element slot
    a: int8 = size([18, 19], 0)  # tpyc: settled(18: int32) settled(19: int32)
    b: int8 = rsize([20, 21], 0)  # tpyc: settled(20: int32) settled(21: int32)
    d: int8 = keys({22: 23}, 0)  # tpyc: settled(22: int32) settled(23: int32)
    e: int8 = size([24 for _ in range(n)], 0)  # tpyc: settled(24: int32)
    f: int8 = size([25] * n, 0)  # tpyc: settled(25: int32)
    print("o_loser", a, b, d, e, f)


def packs() -> None:
    # a pack laid out inside an overloaded call holds the object itself
    node = Node(30)  # tpyc: settled(30: int32)
    print("o_pack", count(bump(node, node), b"s"), count(last(31, 32), "s"))  # tpyc: settled(31: int32) settled(32: int32)
    node.v += 10  # tpyc: settled(10: int32)
    print("o_alias", node.v)


def main() -> None:
    winners(True, 2)
    packs()
