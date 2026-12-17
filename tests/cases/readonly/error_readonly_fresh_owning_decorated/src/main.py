# A fresh readonly container at an owning element parameter of a
# `@readonly` function is refused as at its `readonly[Iterable[Own[A]]]`
# spelling: the decorator makes the parameter readonly, and the callee
# still takes the elements over (LANGUAGE_FEATURES.md "Readonly locals").
from typing import Iterable

from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["A"]:
        return A(self.v + 100)


def mkl() -> Own[readonly[list[A]]]:
    return [A(1)]


@readonly
def take_all(it: Iterable[Own[A]]) -> int32:
    s = 0
    for x in it:
        x.v += 1
        s += x.v
    return s


def f() -> None:
    print(take_all(mkl()))  # tpyc: error(/Cannot pass readonly\[list\[A\]\] into an owning iterable in argument 'it'$/)


f()
