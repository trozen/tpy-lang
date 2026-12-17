# A fresh readonly result stored into an element of a mutable list is
# refused (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> None:
    xs: list[A] = [A(0)]
    xs[0] = mk(1)  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in .* -- use copy/)
    print(xs[0].v)


f()
