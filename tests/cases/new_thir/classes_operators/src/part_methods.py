# How a method says whether it changes its object, one method that stands for two, and a key that
# `__getitem__` takes over.
from typing import Self
from shapes import Point, give
from tpy import *


class Counted:
    count: int32
    p: Point

    def __init__(self) -> None:
        self.count = 0
        self.p = Point(1)
        # In a constructor.
        self[0].n += self[1].n

    # It may change the object, which a `__getitem__` does not without this word.
    @readonly(False)
    def __getitem__(self, k: int32) -> Point:
        self.count += 1
        return self.p

    def __len__(self: readonly[Self]) -> int32:
        return self.count

    # Each of these is two methods, for an object that may be changed and for a readonly one.
    @auto_readonly
    def part(self) -> Point:
        return self.p

    @auto_readonly
    def number(self, more: int32 = 1) -> int32:
        return self.p.n + more

    def twice(self) -> int32:
        # In a method, on itself.
        self.part().n *= 2
        return self.number()


class Points:
    p: Point

    def __init__(self, n: int32) -> None:
        self.p = Point(n)

    def __getitem__(self, k: int32) -> Point:
        return self.p


class Keeps:
    # Its getter takes the key over.
    last: Point

    def __init__(self) -> None:
        self.last = Point(0)

    @readonly(False)
    def __getitem__(self, k: Own[Point]) -> Point:
        self.last = k
        self.last.n += 10
        return self.last


def look(c: readonly[Counted]) -> int32:
    return c.part().n + c.number(10)


def counted() -> None:
    c = Counted()
    print("counted:", c.count)
    p = c[5]
    p.n = 7
    print("counted:", c.p.n)
    print("counted:", bool(c))
    print("counted:", c.count)


def pairs() -> None:
    c = Counted()
    c.part().n = 3
    p = c.part()
    p.n += 1
    print("pair:", look(c))
    print("pair:", c.twice())
    print("pair:", look(c))


def readonly_later(a: readonly[Points], b: readonly[Counted]) -> None:
    # A name is readonly everywhere if it is given a readonly object once.
    s = Points(4)
    print("later:", s[0].n)
    s = a
    print("later:", s[0].n)
    c = Counted()
    print("later:", c.part().n)
    c = b
    print("later:", c.part().n)


def keys() -> None:
    d = Keeps()
    # A new one, and one that nobody needs any longer.
    d[give(2, "key")].n += 100
    print("key:", d.last.n)
    k = Point(1)
    print("key:", d[k].n)


def main() -> None:
    counted()
    pairs()
    readonly_later(Points(5), Counted())
    keys()
