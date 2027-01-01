# What the other files share.
from tpy import *


class Point:
    n: int
    name: str

    def __init__(self, n: int, name: str) -> None:
        self.n = n
        self.name = name

    def last(self, k: int) -> int:
        # Method: `p` is `self` first, then the object of the last round.
        p = self
        for i in range(k):
            p = Point(self.n + i, "last")
            p.n += 1
        p.n += 10
        return p.n


class Pair:
    a: Point
    b: Point

    def __init__(self, n: int) -> None:
        # Constructor: the object of the last round goes into a field.
        p = Point(n, long("a"))
        for i in range(2):
            p = Point(p.n * 2 + i, p.name + "!")
        self.a = Point(p.n, p.name)
        self.b = Point(n + 1, long("b"))

    def first(self) -> Point:
        return self.a


def long(name: str) -> str:
    return name + ", long enough for the heap"


def same(p: Point) -> Point:
    return p


def make(n: int) -> Own[Pair]:
    return Pair(n)


def show(p: Point) -> None:
    print("show", p.n)
    print("show", p.name)
