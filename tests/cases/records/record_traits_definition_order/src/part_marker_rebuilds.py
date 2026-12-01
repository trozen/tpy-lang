# A `Send` alias kept over a class of this module while it registers, then
# rebuilt there (a `Self` substituted, a bound attached, a recursive alias
# finalized, a recursive union's optional fixed), or substituted after its
# records are solved (a protocol's requirement at the implementation's type
# arguments, a @dynamic protocol's inherited member, an imported alias).
from __future__ import annotations

from typing import Protocol, Self

from tpy import Own, Send, ValueType, copy, dynamic, int32

from part_shape import ImpInt, ImpPair, Item

type M[T] = Send[T]
type Tree[T] = int32 | list[Tree[T]]


class Node:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    # `Self` substituted under the alias while Node is registered.
    def plus(self, other: M[Self]) -> int32:  # tpyc: ok
        return self.x


class HasF(Protocol):
    def f(self) -> int32: ...


class Base[T]:
    def __init__(self, x: T) -> None:
        # The field stores its own copy of a reference-type T (CPython
        # would share it): the warning names that copy.
        self.x = x  # tpyc: warning(/may copy T into field/)


# A bound attached under the alias in a base.
class Mid[T: HasF](Base[M[list[T]]]):  # tpyc: ok
    pass


class Leaf:
    def f(self) -> int32:
        return 3


# A generic recursive alias finalized under the alias.
class Forest:
    t: M[Tree[Leaf]]

    def __init__(self) -> None:
        self.t = 7


# A recursive union under the alias, its `| None` rewritten to an optional of
# the alias while the module registers (the declaration is the subject).
class Lit:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Add:
    children: list[Expr]

    def __init__(self) -> None:
        self.children = []


type Expr = Lit | Add


class Exprs:
    e: M[list[Expr | None]]  # tpyc: ok


# A protocol requirement over `Send[T]`, met at `int32`.
class Sink[T](Protocol):
    def put(self, xs: list[Send[T]]) -> int32: ...


class ListSink(Sink[int32]):  # tpyc: ok
    def put(self, xs: list[int32]) -> int32:
        return len(xs)


# A @dynamic protocol over `Send[T]` at a class defined after it: the
# inherited member names the class, which the header declares first.
class Getter[T](Protocol):
    def get(self, x: Send[T]) -> int32: ...


@dynamic
class DynGetter(Getter["Later"], Protocol):  # tpyc: ok
    pass


class Later:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def read_later(g: DynGetter, x: Later) -> int32:
    return g.get(x)


class LaterGetter:
    def get(self, x: Later) -> int32:
        return x.n


# Imported plain aliases expanded under the alias: the marker over each is
# canonicalized as written over the type itself.
def total(xs: list[M[ImpInt]], p: M[ImpPair]) -> int32:
    a, b = p
    local: M[ImpPair] = (Item(1), 2)  # a local's annotation alike
    return len(xs) + a.x + b + local[1]


# A class holding a copyable class through a marker kept over its storage
# (the bound `U: ValueType` attached under the alias) stays copyable.
class Tok:
    n: int32

    def __init__(self) -> None:
        self.n = 1


class Slot[T]:
    field: T


class TokSlot[U: ValueType](Slot[M[tuple[Tok, U]]]):
    pass


class Closed(TokSlot[int32]):
    pass


def clone(c: Closed) -> Own[Closed]:
    return copy(c)  # tpyc: ok


def main() -> None:
    print("rebuild self:", Node(1).plus(Node(2)))
    m = Mid[Leaf]([Leaf()])
    print("rebuild bound:", len(m.x))
    Forest()
    print("rebuild alias: ok")
    print("rebuild optional alias: ok")
    print("substitute protocol:", ListSink().put([1, 2]))
    print("substitute dynamic:", read_later(LaterGetter(), Later(5)))
    print("imported alias:", total([1, 2], (Item(3), 4)))
