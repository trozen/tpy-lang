# A member reached through a readonly value's `__deref__` runs that
# `__deref__` on a readonly receiver: it must be declared readonly.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import Own, int32, readonly


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Handle:
    cell: Cell

    def __init__(self, cell: Own[Cell]) -> None:
        self.cell = cell

    @readonly(False)
    def __deref__(self) -> readonly[Cell]:
        self.cell.n += 1
        return self.cell


def visit(h: readonly[Handle]) -> int32:
    return h.n  # tpyc: error(/Cannot call non-readonly method '__deref__' on readonly reference: 'Handle.__deref__' is declared @readonly\(False\)/)


print(visit(Handle(Cell(5))))
