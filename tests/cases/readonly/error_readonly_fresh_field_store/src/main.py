# A fresh readonly result stored into a mutable field is refused
# (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


class H:
    a: A

    def __init__(self) -> None:
        self.a = A(0)


def f() -> None:
    h = H()
    h.a = mk(1)  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in .* -- use copy/)
    print(h.a.v)


f()
