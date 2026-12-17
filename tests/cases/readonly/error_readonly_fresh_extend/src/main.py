# A fresh readonly container at a mutable owning element slot is refused as
# a name holding it is: `extend` would take its elements over
# (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mkl() -> Own[readonly[list[A]]]:
    return [A(1)]


def f() -> None:
    ys: list[A] = []
    ys.extend(mkl())  # tpyc: error(/Cannot pass readonly\[list\[A\]\] as mutable Iterable\[Own\[A\]\] in argument 'iterable'/)
    print(len(ys))


f()
