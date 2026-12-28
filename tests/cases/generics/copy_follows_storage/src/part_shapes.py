# The shapes a class can hold its `T` in without storing one, each copied at a
# `@nocopy` argument.
from __future__ import annotations
from tpy import Array, Ptr, copy, int32, take_ptr
from fixtures import N


class Phantom[T]:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class MaybePoints[T]:
    p: Ptr[T] | None  # tpyc: warning(/redundant/)
    k: int32

    def __init__(self, p: Ptr[T] | None, k: int32) -> None:
        self.p = p
        self.k = k


class Tree[T]:
    at: Ptr[T]
    kids: list[Tree[T]]

    def __init__(self, at: Ptr[T]) -> None:
        self.at = at
        self.kids = []


class Base[A, B]:
    a: A
    b: Ptr[B]
    k: int32

    def __init__(self, a: A, b: Ptr[B]) -> None:
        self.a = a
        self.b = b
        self.k = 1


# The arguments reach the base in the other order: only `Y` is stored.
class Swapped[X, Y](Base[Y, X]):
    pass


def phantom() -> None:
    a = Phantom[N](1)
    b = copy(a)  # tpyc: ok
    b.k = 2
    print("phantom", a.k, b.k)


def optional_pointer() -> None:
    n = N(3)
    a = MaybePoints[N](take_ptr(n), 1)
    b = copy(a)  # tpyc: ok
    b.k = 2
    b.p = None
    print("optional", a.k, b.k, a.p is None, b.p is None)


def recursive() -> None:
    n = N(4)
    t = Tree[N](take_ptr(n))
    u = copy(t)  # tpyc: ok
    u.at.k = 5
    print("recursive", len(t.kids), len(u.kids), n.k)


def bases() -> None:
    n = N(6)
    a = Swapped[N, int32](1, take_ptr(n))
    b = copy(a)  # tpyc: ok
    b.k = 2
    b.b.k = 7
    print("bases", b.a, a.k, b.k, n.k)


def empty_array() -> None:
    # A zero-length array stores no element either.
    a = Array[N, 0]()
    b = copy(a)  # tpyc: ok
    print("empty", len(b))


def main() -> None:
    phantom()
    optional_pointer()
    recursive()
    bases()
    empty_array()
