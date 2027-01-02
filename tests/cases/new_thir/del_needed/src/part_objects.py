# The same for objects that are handed over, and for what an error would leave behind.
from tpy import *


class Ends:
    name: str
    n: int32

    def __init__(self, name: str) -> None:
        self.name = name + ", long enough for the heap"
        self.n = 1

    def __del__(self) -> None:
        print("end", self.name)
        print("end", self.n)

    def change(self) -> int32:
        self.n = 2
        return 3


class Holder:
    e: Ends
    kept: str

    def __init__(self) -> None:
        self.e = Ends("first")
        self.kept = ""


def puts(h: Holder, c: Own[Ends]) -> None:
    o = Holder()
    # The object that is there ends with the store behind this and needs its text: copied.
    h.kept = o.e.name
    o.e = c
    o.e.name = "renamed"


def divided(a: int32, b: int32) -> int32:
    return a // b


def both(a: int32, b: int32) -> None:
    print("both", a * 10 + b)


def order() -> None:
    e = Ends("order")
    # Where the division fails, the end of `e` shows that `change` has run. So that runs first. Only
    # the C++ shows this here: in which order it works out arguments is open.
    both(e.change(), divided(6, 2))


def objects() -> None:
    h = Holder()
    puts(h, Ends("put"))
    print("puts", h.kept)
    order()
