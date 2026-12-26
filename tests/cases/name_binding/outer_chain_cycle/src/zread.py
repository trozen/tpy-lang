# Reads what the star of `yrelay` brings.
from yrelay import *
from yrelay import Cell as Named


def first(cells: Cells) -> Cell:
    return cells[0]


def fill(xs: list[int32], c: Named) -> None:
    xs.item += 1
    c.n += len("abc")


def main() -> None:
    xs = list(1)
    cells: Cells = [Cell(1)]
    fill(xs, first(cells))
    print("zread:", xs.item, cells[0].n, seen(), step)
