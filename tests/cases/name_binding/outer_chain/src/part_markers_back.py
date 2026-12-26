# `auto_readonly` through a star of a module importing it, below the star of
# `tpy` itself: one object, though no statement of `tpy` defines it. That star
# keeps the `str` the import above it binds.
from tpy import float64 as str
from tpy import *
from tplib.box import *


class Cell:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    cell: Cell

    def __init__(self, n: int32) -> None:
        self.cell = Cell(n)

    @auto_readonly
    def get(self) -> auto_readonly[Cell]:
        return self.cell


def half(v: str) -> str:
    return v / 2.0


def main() -> None:
    held = Box(Holder(1))
    held.get().get().n += 1
    print("marker, the star of tpy above:", held.get().get().n)
    print("kept by the star of tpy:", half(3.0))
