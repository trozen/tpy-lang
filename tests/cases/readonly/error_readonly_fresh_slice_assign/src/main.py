# A fresh readonly container assigned to a slice of a mutable list is
# refused as `extend` refuses it (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mkl() -> Own[readonly[list[A]]]:
    return [A(1)]


def f() -> None:
    ys: list[A] = []
    ys[0:0] = mkl()  # tpyc: error(/Cannot pass readonly\[list\[A\]\] as mutable Iterable\[Own\[A\]\] in slice assignment/)
    print(len(ys))


f()
