# `auto_readonly` through a star of a module importing it, above the star of
# `tpy` itself: one object, though no statement of `tpy` defines it.
from tplib.box import *
from tpy import *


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


def main() -> None:
    held = Box(Holder(1))
    held.get().get().n += 1
    print("marker, the star of tpy below:", held.get().get().n)
