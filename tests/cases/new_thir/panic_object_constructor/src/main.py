# An overflow in a constructor, after some fields have their values, inside another constructor's call.
from tpy import *


class Inner:
    name: str
    n: int32

    def __init__(self, n: int32) -> None:
        self.name = "inner, long enough for the heap"
        print(self.name)
        # `name` has its value, `n` gets none.
        self.n = n + 2147483647


class Outer:
    name: str
    n: int32

    def __init__(self, i: Inner, name: str) -> None:
        self.name = name
        self.n = i.n


def main() -> None:
    a = Outer(Inner(0), "outer, long enough for the heap")
    print(a.n)
    print(Outer(Inner(1), a.name).n)


main()
