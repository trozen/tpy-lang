# A readonly object held by a name or a field runs the readonly variant of a
# @dispatch pair. The object is read after the operator: a mutating pick shows
# as a count above 0.
from __future__ import annotations
from typing import Iterator
from tpy import Own, dispatch, int32, readonly
from meters import Meter, make


def find(n: int32) -> Own[readonly[Meter]] | None:
    if n < 0:
        return None
    return Meter(n)


class Panel:
    m: readonly[Meter]

    def __init__(self, n: int32) -> None:
        self.m = Meter(n)


class Spare:
    pass


class Table:
    writes: int32

    def __init__(self) -> None:
        self.writes = 0

    @dispatch
    @readonly
    def __getitem__(self, i: int32) -> int32:
        return i * 2

    @dispatch
    @readonly(False)
    def __getitem__(self, i: int32) -> int32:
        self.writes += 1
        return i * 2


class Desk:
    t: readonly[Table]

    def __init__(self) -> None:
        self.t = Table()


def param(m: readonly[Meter]) -> None:
    print("pair param", -m, m + 1, 1 + m, m.writes)  # tpyc: ok


def owned_local() -> None:
    m = make(1)
    a = -m  # tpyc: ok
    b = m + 1  # tpyc: ok
    c = 1 + m  # tpyc: ok
    print("pair owned", a, b, c, m.writes)


def divide() -> None:
    m = make(3)
    # No numeric conversion comes first: `/` runs the class's own method.
    print("pair divide", m / 2, 6 / m, m.writes)  # tpyc: ok


def narrowed_optional() -> None:
    m = find(2)
    if m is not None:
        a = -m  # tpyc: ok
        b = m + 1  # tpyc: ok
        c = 1 + m  # tpyc: ok
        print("pair optional", a, b, c, m.writes)


def field(p: Panel) -> None:
    # The panel is mutable, the object in its field is not.
    a = -p.m  # tpyc: ok
    b = p.m + 1  # tpyc: ok
    c = 1 + p.m  # tpyc: ok
    print("pair field", a, b, c, p.m.writes)


def narrowed_isinstance(x: readonly[Meter | Spare]) -> None:
    if isinstance(x, Meter):
        print("pair isinstance", -x, x + 1, 1 + x, x.writes)  # tpyc: ok


def subscript(d: Desk) -> None:
    # A subscript picks its variant by the same rule.
    print("pair subscript", d.t[3], d.t.writes)  # tpyc: ok


def frame() -> Iterator[int32]:
    m = make(4)
    yield -m  # tpyc: ok
    yield m + 1  # tpyc: ok
    yield 1 + m  # tpyc: ok
    yield m.writes


def main() -> None:
    param(Meter(5))
    owned_local()
    divide()
    narrowed_optional()
    field(Panel(3))
    narrowed_isinstance(Meter(6))
    subscript(Desk())
    print("pair generator", [x for x in frame()])
