# A member read through a pointer at a bare open `T` has no declaration form
# yet (BUGS.md#generic-ptr-member-decl-refused): refused, not copied.
from __future__ import annotations
from tpy import Own, Ptr, int32


class Cell[T]:
    v: T

    def __init__(self, v: Own[T]) -> None:
        self.v = v


def cell_ptr[T](c: Cell[T]) -> Ptr[Cell[T]]:
    return c


def read[T](c: Cell[T], d: Cell[T]) -> T:
    x = cell_ptr(c).v  # tpyc: error(/decl\.slot_type/)
    c.v = d.v
    return x


def main() -> None:
    print(read(Cell(1), Cell(2)))


main()
