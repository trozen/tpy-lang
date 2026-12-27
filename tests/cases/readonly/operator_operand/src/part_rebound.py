# The other operand is an integer local rebound later, so its width is not
# known yet at the operator: the readonly object keeps its access all the same.
from __future__ import annotations
from tpy import Own, auto_readonly, int32, readonly
from fixtures import Vec
from meters import Meter


class Panel:
    m: readonly[Meter]
    k: Meter

    def __init__(self, n: int32) -> None:
        self.m = Meter(n)
        self.k = Meter(n)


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


class Level:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __lt__(self, k: int32) -> bool:
        return self.n < k

    def __gt__(self, k: int32) -> bool:
        return self.n > k


def single_method(v: readonly[Vec], y: int32) -> None:
    x = 5
    print("rebound single", v + x, x + v)  # tpyc: ok
    x = y
    print("rebound to", x)


def pair_left(p: Panel, r: readonly[Panel], y: int32) -> None:
    x = 5
    print("rebound left", p.m + x, r.k + x, p.m.writes, r.k.writes)  # tpyc: ok
    x = y


def pair_right(p: Panel, r: readonly[Panel], y: int32) -> None:
    x = 5
    a = x + p.m  # tpyc: ok
    b = x + r.k  # tpyc: ok
    x = y
    print("rebound right", a, b, p.m.writes, r.k.writes)


def borrowed_result(r: Room, y: int32) -> None:
    x = 5
    c = r.s + x  # tpyc: ok
    x = y
    print("rebound borrowed", c.n)


def comparison(v: readonly[Level], y: int32) -> None:
    x = 5
    print("rebound compare", v < x, x > v, v > x)  # tpyc: ok
    x = y


def main() -> None:
    single_method(Vec(1), 2)
    pair_left(Panel(3), Panel(4), 2)
    pair_right(Panel(3), Panel(4), 2)
    borrowed_result(Room(), 2)
    comparison(Level(2), 2)
