# A tuple result: each element is as declared, and an operator inside a tuple
# literal lends what its method lends.
from __future__ import annotations
from tpy import Own, ValueType, auto_readonly, copy, int32, pure, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __neg__(self) -> readonly[P]:
        return self

    def __add__(self, k: int32) -> P:
        return KEPT

    def me(self) -> P:
        return self


KEPT = P(50)


class Pair:
    t: tuple[P, int32]

    def __init__(self) -> None:
        self.t = (P(1), 2)

    # element: the lent element is declared readonly
    @pure
    def get(self) -> tuple[readonly[P], int32]:
        return self.t  # tpyc: ok

    # whole: `readonly` on the tuple is readonly on each element
    @pure
    def whole(self) -> readonly[tuple[P, int32]]:
        return self.t  # tpyc: ok

    # owned: an owned slot takes a copy, warned as ever
    @pure
    def taken(self) -> Own[tuple[P, int32]]:
        return self.t  # tpyc: warning(/copies/)

    # literal: one lent element beside one that is not
    @pure
    def beside(self) -> tuple[readonly[P], P]:
        return (self.t[0], KEPT)  # tpyc: ok

    # walrus: the bound literal is judged as the literal itself
    @pure
    def bound(self) -> tuple[P, readonly[P]]:
        return (u := (KEPT, self.t[0]))  # tpyc: ok

    # property: the marked element follows the receiver
    @property
    def pair(self) -> tuple[auto_readonly[P], int32]:
        return self.t  # tpyc: ok


# value_bound: a value type is copied out, no `readonly` needed
class Cell[T: ValueType]:
    def __init__(self, v: T) -> None:
        self.v = v

    def __neg__(self) -> T:
        return self.v  # tpyc: ok

    @pure
    def pair(self) -> tuple[T, int32]:
        return (self.v, 1)  # tpyc: ok


def main() -> None:
    pair = Pair()
    a = pair.get()
    b = pair.whole()
    c = pair.taken()
    pair.t[0].n = 9
    print("tuple field", a[0].n, b[0].n, pair.t[0].n, c[1])
    d = pair.beside()
    e = pair.pair
    e[0].n += 1  # tpyc: ok
    d[1].n += 1  # tpyc: ok
    print("tuple elements", d[0].n, pair.t[0].n, KEPT.n)
    g = pair.bound()
    g[0].n += 1  # tpyc: ok
    pair.t[0].n += 1
    print("walrus", KEPT.n, g[1].n)
    k = Cell(6)
    print("value_bound", -k, k.pair()[0])
    p = P(3)
    # literal: a tuple owns its elements, so the lent operand is copied
    # there, warned as the method call beside it
    t = (p + 1, 1)  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/)
    u = (p.me(), 1)  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/)
    w = (copy(p + 1), 1)  # tpyc: ok
    x = (-p, 1)  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/)
    print("literal", t[0].n, u[0].n, w[0].n, x[0].n)
    # the copy is what the warning is for: CPython shows the write
    p.n = 4
    print("literal operand", p.n)
    # builtin: a builtin operator makes a new value
    xs = [1, 2]
    s = "a"
    v = (xs + [3], s + "b", 1)  # tpyc: ok
    print("builtin", len(v[0]), v[1], xs)
