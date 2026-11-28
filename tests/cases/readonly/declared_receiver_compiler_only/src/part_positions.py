# Readonly-receiver positions CPython does not run: a `__deref__` hop, a
# `__span__` conversion, and the receiver-selected `@dispatch` `__iter__`.
from typing import Iterator
from tpy import Own, Span, dispatch, int32, readonly


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def get(self) -> int32:
        return self.n


class Handle:
    cell: Cell

    def __init__(self, cell: Own[Cell]) -> None:
        self.cell = cell

    @readonly
    def __deref__(self) -> readonly[Cell]:
        return self.cell


class Buf:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [4, 5]

    @readonly
    def __span__(self) -> Span[readonly[int32]]:
        return self.xs


class Bag:
    n: int32

    def __init__(self) -> None:
        self.n = 2

    # A mutable receiver runs this one, a readonly receiver the next.
    @dispatch
    def __iter__(self) -> Iterator[int32]:
        self.n += 1
        return iter(range(self.n))

    @dispatch
    @readonly
    def __iter__(self) -> Iterator[int32]:
        return iter(range(self.n))


def first(xs: Span[readonly[int32]]) -> int32:
    return xs[0]


def total(b: readonly[Bag]) -> int32:
    t = 0
    # A readonly receiver runs the declared-readonly variant.
    for x in b:  # tpyc: ok
        t += x
    return t


def run(h: readonly[Handle], b: readonly[Buf]) -> None:
    print("deref", h.n, h.get())  # tpyc: ok
    print("span", first(b))  # tpyc: ok


def main() -> None:
    run(Handle(Cell(9)), Buf())
    bag = Bag()
    print("dispatch readonly", total(bag), bag.n)
    for _ in bag:
        pass
    print("dispatch mutable", bag.n)
