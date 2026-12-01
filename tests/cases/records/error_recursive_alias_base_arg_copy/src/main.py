# `Sub(Base[Tree[Own[N]]])`, @nocopy `N`: the base's copy into its field is refused like its
# `Box[Own[N]]` twin (BUGS.md#class-own-arg-formation-census).
from __future__ import annotations

from tpy import Own, int32, nocopy


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


type Tree[T] = Box[T] | list[Tree[T]]


class Base[T]:
    t: T

    def __init__(self, t: T) -> None:
        self.t = t  # tpyc: error(/cannot copy non-copyable type 'Tree\[Own\[N\]\]' into field/)


class Sub(Base[Tree[Own[N]]]):
    def __init__(self, t: Tree[Own[N]]) -> None:
        super().__init__(t)


def main() -> None:
    print(1)


main()
