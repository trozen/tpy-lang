# A class with both methods whose `__iter__` hands out a view of its own
# storage: a loop, a comprehension and a generator call it.
from typing import Iterator
from tpy import auto_readonly, int32, readonly, Span, SpanIter


class Cell:
    v: int32

    def __init__(self, v: int32):
        self.v = v


class Shelf:
    cells: list[Cell]
    done: bool

    def __init__(self):
        self.cells = [Cell(1), Cell(2)]
        self.done = False

    @auto_readonly
    def __span__(self) -> Span[auto_readonly[Cell]]:
        return self.cells

    @readonly
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())

    # Steps the second cell only.
    def __next__(self) -> Cell:
        if self.done:
            raise StopIteration
        self.done = True
        return self.cells[1]


def cells(s: Shelf) -> Iterator[readonly[Cell]]:
    for c in s:
        yield c


def values(s: Shelf) -> Iterator[int32]:
    for c in s:
        yield c.v


def main() -> None:
    s = Shelf()
    total = 0
    for c in s:
        total += c.v
    print("view", total, [c.v for c in s], list(values(s)))
    # The loop variable is the shelf's own cell: it sees a write made
    # through the shelf.
    i = 0
    for c in s:
        s.cells[i].v += 10
        i += 1
        print("written in the loop", c.v)
    # So does the one a generator holds while it is suspended.
    i = 0
    for c in cells(s):
        s.cells[i].v += 100
        i += 1
        print("written between steps", c.v)
