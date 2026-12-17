# A fresh readonly container at a mutable owning element parameter
# (`Iterable[Own[A]]`) is refused: the callee takes its elements over
# (LANGUAGE_FEATURES.md "Readonly locals").
from typing import Iterable

from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mkl() -> Own[readonly[list[A]]]:
    return [A(1)]


def take_it(it: Iterable[Own[A]]) -> int32:
    s = 0
    for x in it:
        x.v += 1
        s += x.v
    return s


def f() -> None:
    print(take_it(mkl()))  # tpyc: error(/Cannot pass readonly\[list\[A\]\] as mutable Iterable\[Own\[A\]\] in argument 'it'$/)


f()
