# A dispatched `__iter__` pair, both a view of the class's own list: a loop over
# a writable object runs the mutable one, and its loop variable may be kept.
from tpy import auto_readonly, dispatch, int32, readonly, Span, SpanIter


class Cell:
    v: int32

    def __init__(self, v: int32):
        self.v = v


class Row:
    cells: list[Cell]

    def __init__(self):
        self.cells = [Cell(1), Cell(2)]

    @auto_readonly
    def __span__(self) -> Span[auto_readonly[Cell]]:
        return self.cells

    @dispatch
    def __iter__(self) -> SpanIter[Cell]:
        return SpanIter(self.__span__())

    @dispatch
    @readonly
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())


def total(r: readonly[Row]) -> int32:
    t = 0
    for c in r:
        t += c.v
    return t


def main() -> None:
    r = Row()
    kept = Cell(0)
    for c in r:
        if c.v == 1:
            kept = c  # tpyc: ok
    # The row's own cell was kept: the write reaches it.
    kept.v = 7
    print("dispatch kept", kept.v, r.cells[0].v, total(r))
