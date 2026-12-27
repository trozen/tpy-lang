# Which overload a `Copyable` parameter wins follows what the class stores: a
# generic that stores no `T` is copyable, a holder of a union with an object
# that cannot be copied is not.
from __future__ import annotations
from typing import Iterator, Protocol
from tpy import Copyable, dispatch, int32, nocopy
from tplib.array_list import ArrayList


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class W[T]:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def get(self) -> int32:
        return self.k


class HasK(Protocol):
    def get(self) -> int32: ...


class HasLen(Protocol):
    def __len__(self) -> int32: ...


class Holder:
    u: N | int32
    k: int32

    def __init__(self, k: int32) -> None:
        self.u = k
        self.k = k

    def get(self) -> int32:
        return self.k


def gen() -> Iterator[int32]:
    yield 1


@dispatch
def iterated(x: Copyable) -> int32:
    return 1


@dispatch
def iterated(x: Iterator[int32]) -> int32:
    return 7


@dispatch
def sized(x: Copyable) -> int32:
    return 1


@dispatch
def sized(x: HasLen) -> int32:
    return 7


@dispatch
def choose(x: Copyable) -> int32:
    return 1


@dispatch
def choose(x: HasK) -> int32:
    return x.get()


def main() -> None:
    print("generic", choose(W[N](7)), choose(W[int32](7)))  # tpyc: ok
    print("union", choose(Holder(7)))  # tpyc: ok
    a: ArrayList[N, 2] = ArrayList()
    print("array_list", sized(a))  # tpyc: ok
    # A generator object cannot be copied.
    print("generator", iterated(gen()))  # tpyc: ok


main()
