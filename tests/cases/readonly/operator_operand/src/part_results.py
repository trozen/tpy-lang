# What an operator on a readonly object returns: a borrowed result still
# refers to the object, a fresh one is the caller's own.
from __future__ import annotations
from tpy import Own, auto_readonly, int32, readonly


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Box:
    cell: Cell

    def __init__(self, cell: Own[Cell]) -> None:
        self.cell = cell

    @auto_readonly
    def __add__(self, k: int32) -> auto_readonly[Cell]:
        return self.cell

    @auto_readonly
    def __neg__(self) -> auto_readonly[Cell]:
        return self.cell


class V:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, k: int32) -> readonly[V]:
        return self

    def __radd__(self, k: int32) -> readonly[V]:
        return self

    def __neg__(self) -> readonly[V]:
        return self

    def __mul__(self, k: int32) -> Own[V]:
        return V(self.n * k)

    def __invert__(self) -> Own[V]:
        return V(-self.n)


def borrowed(v: readonly[V], w: V) -> None:
    a = v + 1  # tpyc: ok
    b = 1 + v  # tpyc: ok
    c = -v  # tpyc: ok
    # `w` is the same object: the results show the write.
    w.n = 50
    print("borrowed", a.n, b.n, c.n)


def fresh(v: readonly[V]) -> None:
    a = v * 2  # tpyc: ok
    b = ~v  # tpyc: ok
    a.n += 1
    b.n += 1
    print("fresh result", a.n, b.n, v.n)


def follows_receiver(b: readonly[Box], w: Box) -> None:
    # The readonly half of an @auto_readonly operator.
    x = b + 1  # tpyc: ok
    y = -b  # tpyc: ok
    w.cell.n = 70
    print("auto readonly", x.n, y.n)


def main() -> None:
    v = V(2)
    borrowed(v, v)
    fresh(V(3))
    b = Box(Cell(1))
    follows_receiver(b, b)
