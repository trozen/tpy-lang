# A hoisted bare open `T` local bound in one branch from a member read through
# a pointer is refused like its straight-line twin (user decision D1a,
# BUGS.md#generic-ptr-member-decl-refused): refused, not copied.
from __future__ import annotations
from tpy import Own, Ptr


class Cell[T]:
    v: T

    def __init__(self, v: Own[T]) -> None:
        self.v = v


def cell_ptr[T](c: Cell[T]) -> Ptr[Cell[T]]:
    return c


def read[T](c: bool, cc: Cell[T], xs: list[T]) -> T:
    if c:
        x = cell_ptr(cc).v  # tpyc: error(/decl\.slot_type/)
    else:
        x = xs[0]
    return x


def main() -> None:
    print(read(True, Cell(1), [2]))


main()
