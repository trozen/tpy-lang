# Operators on a readonly object where the CPython stubs cannot stand in: a user
# `__deref__`, and a @dispatch pair whose mutating variant is declared first.
from __future__ import annotations
from tpy import Ptr, auto_readonly, dispatch, int32, readonly


class Dial:
    writes: int32

    def __init__(self) -> None:
        self.writes = 0

    @dispatch
    @readonly(False)
    def __neg__(self) -> int32:
        self.writes += 1
        return 21

    @dispatch
    @readonly
    def __neg__(self) -> int32:
        return 11

    @dispatch
    @readonly(False)
    def __add__(self, k: int32) -> int32:
        self.writes += 1
        return 200 + k

    @dispatch
    @readonly
    def __add__(self, k: int32) -> int32:
        return 100 + k

    @dispatch
    @readonly(False)
    def go(self) -> int32:
        self.writes += 1
        return 40

    @dispatch
    @readonly
    def go(self) -> int32:
        return 30


class Panel:
    m: readonly[Dial]

    def __init__(self) -> None:
        self.m = Dial()

    @auto_readonly
    def own(self) -> auto_readonly[Panel]:
        return self


class Handle:
    p: Ptr[Panel]

    def __init__(self, p: Panel) -> None:
        self.p = p

    @readonly
    def __deref__(self) -> Panel:
        return self.p


def through_deref(h: readonly[Handle], g: Handle, p: Panel) -> None:
    # `m` is declared readonly in Panel, which the handle reaches by __deref__.
    print("deref", -h.m, h.m + 1, p.m.writes)  # tpyc: ok
    print("deref, mutable handle", -g.m, g.m + 1, p.m.writes)  # tpyc: ok


def method_through_deref(h: readonly[Handle], g: Handle, p: Panel) -> None:
    # __deref__ hands the panel out mutable, so C++ runs the mutable `own` even
    # where the handle is readonly; `m` is readonly all the same.
    print("deref method", -h.own().m, h.own().m.go(), p.m.writes)  # tpyc: ok
    print("deref method, mutable handle", -g.own().m, g.own().m.go(), p.m.writes)  # tpyc: ok


def mutating_first(d: readonly[Dial], m: Dial) -> None:
    # Declaration order does not matter: the receiver's access picks.
    print("readonly", -d, d + 1, d.writes)  # tpyc: ok
    print("mutable", -m, m + 1, m.writes)  # tpyc: ok


def main() -> None:
    p = Panel()
    h = Handle(p)
    through_deref(h, h, p)
    method_through_deref(h, h, p)
    mutating_first(Dial(), Dial())


main()
