# What an operator lends from a readonly object stays readonly when the other
# operand is an integer local rebound later.
from __future__ import annotations
from tpy import Own, auto_readonly, int32, readonly


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Shelf:
    cell: Cell

    def __init__(self, cell: Own[Cell]) -> None:
        self.cell = cell

    @auto_readonly
    def __add__(self, k: int32) -> auto_readonly[Cell]:
        return self.cell


class Room:
    s: readonly[Shelf]

    def __init__(self) -> None:
        self.s = Shelf(Cell(1))


def use(r: Room, y: int32) -> None:
    x = 5
    c = r.s + x
    x = y
    c.n = 99  # tpyc: error(/Cannot mutate readonly reference/)


use(Room(), 2)
