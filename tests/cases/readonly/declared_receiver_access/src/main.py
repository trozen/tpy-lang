# A readonly receiver runs a method only when it is declared readonly, in any
# module: explicit, implicit dunder, super(), an Fn slot, overload selection.
from typing import Iterator, Protocol
from tpy import Fn, Span, dispatch, int32, readonly
from provider import Gauge, Probe
import part_async
import part_dunders
import part_self_ro
import part_shallow
import part_stdlib
import part_unwritten


class Bag:
    items: list[int32]

    def __init__(self) -> None:
        self.items = [3, 4]

    @readonly
    def total(self) -> int32:
        return self.items[0] + self.items[1]

    # An implicitly readonly dunder runs a declared-readonly method.
    def __len__(self) -> int:
        return self.total()  # tpyc: ok

    # iter() takes a mutable iterable: a readonly receiver hands it a
    # readonly view of the list (no copy).
    @readonly
    def __iter__(self) -> Iterator[int32]:
        items: Span[readonly[int32]] = self.items
        return iter(items)  # tpyc: ok


class Base:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    @readonly
    def value(self) -> int32:
        return self.v


class Child(Base):
    @readonly
    def twice(self) -> int32:
        # super() in a readonly method runs the declared-readonly parent.
        return super().value() * 2  # tpyc: ok


class Scale:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    @readonly
    def __call__(self, x: int32) -> int32:
        return x * self.k


def apply(f: Fn[[int32], int32], x: int32) -> int32:
    return f(x)


def ro_scale(s: readonly[Scale]) -> int32:
    # A readonly object whose @readonly __call__ fills an Fn slot.
    return apply(s, 5)  # tpyc: ok


def ro_gauge(g: readonly[Gauge]) -> int32:
    # An imported @readonly method on a readonly receiver.
    return g.read()  # tpyc: ok


def ro_probe(p: readonly[Probe]) -> int32:
    # An imported @overload variant whose stub is @pure.
    return p.read(3)  # tpyc: ok


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Tagged(Protocol):
    def tag(self) -> int32: ...


@dispatch
def select(x: Reader, v: int32) -> int32:
    return 1


@dispatch
def select(x: Tagged, v: float) -> int32:
    return 2


# Bound selection: the generic Reader variant takes a declared Gauge.
@dispatch
def select_bound[T: Reader](x: T, v: int32) -> int32:
    return 1


@dispatch
def select_bound(x: Tagged, v: float) -> int32:
    return 2


class Plain:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def read(self) -> int32:
        return self.n

    def tag(self) -> int32:
        return self.n


# Plain does not meet Reader by declaration: only the Tagged variant matches.
@dispatch
def tie_pick[U: Tagged](x: U, y: int32 = 0) -> int32:
    return 2


@dispatch
def tie_pick[T: Reader](x: T) -> int32:
    return 1


def mutate_after(g: Gauge) -> None:
    # The Gauge the readonly view saw is the caller's object: bump shows.
    g.bump()


def main() -> None:
    b = Bag()
    print("implicit", len(b))
    print("iter", [x for x in b])
    print("super", Child(7).twice())
    print("fn", ro_scale(Scale(3)))
    g = Gauge(4)
    print("imported", ro_gauge(g))
    mutate_after(g)
    print("after", ro_gauge(g))
    print("pure stub", ro_probe(Probe(6)))
    # Gauge.read is declared readonly: Reader is selected, in any module.
    print("select", select(g, 3))  # tpyc: ok
    print("bound", select_bound(g, 3))  # tpyc: ok
    print("bound tie", tie_pick(Plain(3)))  # tpyc: ok
    part_self_ro.main()
    part_dunders.main()
    part_async.main()
    part_stdlib.main()
    part_unwritten.main()
    part_shallow.main()


main()
