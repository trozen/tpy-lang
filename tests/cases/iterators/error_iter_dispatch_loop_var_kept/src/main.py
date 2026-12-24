# The loop variable of a class with both methods cannot be kept past the loop:
# here the `__iter__` that runs rebuilds what it lends. CPython runs it; without
# the `__next__` it compiles to a wrong value
# (BUGS.md#dispatched-iter-kept-loop-var-stale).
from typing import Iterator
from tpy import auto_readonly, dispatch, int32, readonly, Span, SpanIter


class Cell:
    v: int32

    def __init__(self, v: int32):
        self.v = v


class Row:
    cells: list[Cell]
    scratch: list[Cell]

    def __init__(self):
        self.cells = [Cell(1), Cell(2)]
        self.scratch = [Cell(0)]

    @auto_readonly
    def __span__(self) -> Span[auto_readonly[Cell]]:
        return self.cells

    @dispatch
    @readonly(False)
    def __iter__(self) -> Iterator[Cell]:
        for i in range(3):
            self.scratch = [Cell(100 + i)]
            yield self.scratch[0]

    @dispatch
    @readonly
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())

    def __next__(self) -> Cell:
        raise StopIteration


def main() -> None:
    r = Row()
    first = Cell(0)
    kept: readonly[Cell] = first
    for c in r:
        if c.v == 100:
            kept = c  # tpyc: error(/may outlive its storage/)
    print(kept.v)


main()
