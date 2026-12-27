# Only `tpy.Copyable` on every overload makes a copy ask for the argument: a
# protocol of the user's that has its name does not, nor does a bound that one
# of two overloads leaves out.
from __future__ import annotations
from typing import Protocol
import tpy
from tpy import Own, copy, dispatch, int32, readonly
from fixtures import N


class Copyable(Protocol):
    def dup(self) -> int32: ...


class SameName[T]:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __copy__[T: Copyable](self) -> Own[SameName[T]]:
        return SameName[T](self.k)


class Overloaded[T]:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    @dispatch
    @readonly(False)
    def __copy__[T: tpy.Copyable](self) -> Own[Overloaded[T]]:
        return Overloaded[T](self.k)

    @dispatch
    @readonly
    def __copy__(self) -> Own[Overloaded[T]]:
        return Overloaded[T](self.k)


def main() -> None:
    a = SameName[N](1)
    b = copy(a)  # tpyc: ok
    b.k = 2
    c = Overloaded[N](3)
    d = copy(c)  # tpyc: ok
    d.k = 4
    print("protocols", a.k, b.k, c.k, d.k)
