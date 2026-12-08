# A readonly argument lands at a concrete parameter of a TPy-bodied
# @readonly callee as at `readonly[P]` (allow-list: concrete_param_type).
from typing import Self
from tpy import readonly, int32, Own
from fixtures import P, area, same
import part_frames
import part_shapes
import part_dunders
import part_dispatch
import part_callbacks


# free function
@readonly
def report(p: P) -> int32:
    return area(p)  # tpyc: ok


@readonly
def keep(p: P) -> readonly[P]:
    return same(p)  # tpyc: ok


# keyword argument
@readonly
def report_kw(p: P) -> int32:
    return area(p=p)  # tpyc: ok


# method
class R:
    k: int32

    def __init__(self) -> None:
        self.k = 10

    @readonly
    def area_of(self, p: P) -> int32:
        return area(p) + self.k  # tpyc: ok

    @readonly
    def report(self, p: P) -> int32:
        return self.area_of(p)  # tpyc: ok


# a generic callee's concrete parameter, as its non-generic twin's
@readonly
def area_with[T](p: P, x: T) -> int32:
    return area(p)


@readonly
def report_generic(p: P) -> int32:
    return area_with(p, 1)  # tpyc: ok


# a @readonly @staticmethod callee
class Calc:
    @staticmethod
    @readonly
    def area(p: P) -> int32:
        return p.w * p.h


@readonly
def report_static(p: P) -> int32:
    return Calc.area(p)  # tpyc: ok


# a method parameter spelled `Self`
class S:
    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def plus(self, o: Self) -> int32:
        return self.n + o.n

    @readonly
    def twice(self, o: Self) -> int32:
        return self.plus(o) * 2  # tpyc: ok


# constructor: a readonly parameter of __init__ passed on
class A:
    n: int32

    def __init__(self, p: readonly[P]) -> None:
        self.n = area(p)  # tpyc: ok


@readonly
def make(p: P) -> Own[A]:
    return A(p)  # tpyc: ok


def main() -> None:
    p = P(2, 3)
    print("free:", report(p), report_kw(p))
    q = keep(p)
    # The result aliases the caller's object: a write after the call shows.
    p.w = 4
    print("free:", q.w, report(p), report_kw(p))
    r = R()
    print("method:", r.report(p))
    print("generic:", report_generic(p), "static:", report_static(p))
    p.h = 5
    print("method:", r.report(p))
    s = S(1)
    t = S(2)
    print("self:", s.twice(t))
    t.n = 5
    print("self:", s.twice(t))
    print("ctor:", make(p).n)
    print("generic:", report_generic(p), "static:", report_static(p))
    part_frames.main()
    part_shapes.main()
    part_dunders.main()
    part_dispatch.main()
    part_callbacks.main()


main()
