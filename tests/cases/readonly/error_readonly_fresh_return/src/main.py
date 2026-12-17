# A fresh readonly result returned at a mutable owned result is refused, as
# at any mutable owning slot (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> Own[A]:
    return mk(1)  # tpyc: error(/Cannot return readonly\[A\] as mutable A in return value -- use copy/)


print(f().v)
