# A fresh readonly result at a mutable owning slot is refused; the remedy is
# copy() or a name of its own (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def take(x: Own[A]) -> int32:
    return x.v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> None:
    print(take(mk(1)))  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in argument 'x' -- use copy\(\.\.\.\) for a mutable copy, or bind it to a name first/)


f()
