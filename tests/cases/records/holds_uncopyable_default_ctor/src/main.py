# The constructor the compiler makes, for a class that holds an object that
# cannot be copied. It stays where the class can be built from it, and a field
# assigned in a branch is still built by it first.
from __future__ import annotations
from typing import Literal
from tpy import int32, nocopy


class Closes:
    def __init__(self) -> None:
        print("open")

    def __del__(self) -> None:
        print("close")


# No `__init__`: the `Literal` field does not stand in the way.
class Held:
    c: Closes
    mode: Literal["r", "w"]


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("del", self.k)


class Hold:
    n: N | None

    def __init__(self) -> None:
        self.n = N(5)


class HoldG[T]:
    n: N | None
    xs: list[T]

    def __init__(self) -> None:
        self.n = N(6)
        self.xs = []


class Outer:
    h: Hold

    def __init__(self, b: bool) -> None:
        print("body")  # tpyc: warning(/field 'h' is not .* default-constructed/)
        if b:
            self.h = Hold()
        else:
            self.h = Hold()


class OuterG[T]:
    h: HoldG[T]
    # Built by `T`'s own default constructor.
    item: T

    def __init__(self, item: T, b: bool) -> None:
        print("body")  # tpyc: warning(/field 'h' is not .* default-constructed/) warning(/field 'item' is not .* default-constructed/)
        if b:
            self.h = HoldG[T]()
            self.item = item  # tpyc: warning(/may copy T into field/)
        else:
            self.h = HoldG[T]()
            self.item = item  # tpyc: warning(/may copy T into field/)


def held() -> None:
    h = Held()  # tpyc: ok
    print("held")


def branch() -> None:
    o = Outer(True)
    print("branch", o.h.n is not None)


def branch_generic() -> None:
    o = OuterG(4, True)
    print("branch generic", o.h.n is not None, o.item)


def main() -> None:
    held()
    branch()
    branch_generic()


main()
