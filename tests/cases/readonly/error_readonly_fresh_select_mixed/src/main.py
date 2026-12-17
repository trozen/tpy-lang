# A select of a named readonly holder and a fresh readonly result at a
# mutable owning slot is refused at the fresh arm (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def take(x: Own[A]) -> int32:
    return x.v


def f(c: bool) -> None:
    p = mk(1)
    print(take(p if c else mk(2)))  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in argument 'x' -- use copy/)


f(True)
