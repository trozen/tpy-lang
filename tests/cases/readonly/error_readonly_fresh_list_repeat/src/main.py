# A repetition of a fresh readonly result at a mutable owned list is refused,
# as its literal is (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> Own[list[A]]:
    return [mk(1)] * 2  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in container literal element -- use copy/)


print(len(f()))
