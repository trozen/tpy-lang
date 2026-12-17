# A fresh readonly container at an owning element slot viewed readonly is
# refused: the slot takes the elements over, which a name holding the
# container copies (LANGUAGE_FEATURES.md "Readonly locals").
from typing import Iterable

from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mkl() -> Own[readonly[list[A]]]:
    return [A(1)]


def take_all(it: readonly[Iterable[Own[A]]]) -> int32:
    s = 0
    for x in it:
        x.v += 1
        s += x.v
    return s


def f() -> None:
    print(take_all(mkl()))  # tpyc: error(/Cannot pass readonly\[list\[A\]\] into an owning iterable in argument 'it'$/)


f()
