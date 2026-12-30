# What a looked-up signature says of each parameter: its kind, its default,
# and its type as the body reads it. shapes_mac.py holds the answers.
from typing import Callable, TypedDict, Unpack
from tpy import int32, pure, readonly

from shapes_mac import check_pair, check_shapes, same_first_param


class Opts(TypedDict):
    w: int32


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def kinds(a: Item, /, b: int32 = 2, *xs: int32, k: int32, d: int32 = 1,
          **o: Unpack[Opts]) -> int32:
    return a.n + b + len(xs) + k + d + o["w"]


@readonly
def reads(a: Item, n: int32) -> int32:
    return a.n + n


@pure
def computes(a: Item, n: int32) -> int32:
    return a.n * n


# `@readonly` covers what a pack holds.
@readonly
def numbers(*xs: int32) -> int32:
    return len(xs)


@readonly
def items(*xs: Item) -> int32:
    return xs[0].n


# Nothing about a callable is readonly.
@readonly
def applies(f: Callable[[int32], int32]) -> int32:
    return f(1)


# A call macro reads its caller's first parameter at the type listed here.
@readonly
def first_pack(*xs: int32) -> int32:
    return len(xs) + same_first_param("first_pack")


@readonly
def first_object(a: Item) -> int32:
    return a.n + same_first_param("first_object")


@readonly
def first_tuple(t: tuple[int32, readonly[Item]]) -> int32:
    return t[0] + same_first_param("first_tuple")


# The same types, told apart by the readonly mark alone.
def bare(n: int32) -> int32:
    return n


@readonly
def marked(n: int32) -> int32:
    return n


@check_shapes
def shapes() -> None:
    print("shapes", kinds(Item(1), 2, 3, k=4, w=5), reads(Item(1), 2),
          computes(Item(2), 3))
    print("readonly", numbers(1, 2), items(Item(3)), applies(lambda x: x + 1))


@check_pair
def pair() -> None:
    print("pair", bare(1), marked(2))


def main() -> None:
    shapes()
    print("first", first_pack(1, 2), first_object(Item(3)),
          first_tuple((4, Item(5))))
    pair()
