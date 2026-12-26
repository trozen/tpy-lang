# `bridge.Cell` names what module `bridge` lacks: refused by that name, never
# read as this module's class of the name.
from __future__ import annotations
import bridge
from tpy import int32


class Cell:
    def __init__(self, n: int32) -> None:
        self.n = n


def read(c: bridge.Cell) -> int32:  # tpyc: error(/'Cell' not found in module 'bridge'/)
    return 17


def main() -> None:
    print(read(Cell(1)), bridge.count)


main()
