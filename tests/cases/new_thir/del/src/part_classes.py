# Kinds of classes: an end that calls something, one that only reads its object, `@nocopy` with an end and
# without, and a class with a name that C++ programs use themselves.
from tpy import *


def down(n: int32) -> int32:
    while n > 0:
        n -= 1
    return n


# What its end calls may be interrupted, and no error may leave an end: Ctrl-C has to wait.
class Waits:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        self.n = down(self.n)
        print("waited", self.n)


class Looks:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    # An end that only reads its object.
    @readonly
    def __del__(self) -> None:
        print("looks", self.n)


@nocopy
class Once:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


@nocopy
class OnceEnds:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        print("once", self.n)


# The name that C++ programs like for what is moved from.
class other:
    name: str
    n: int32

    def __init__(self, name: str) -> None:
        self.name = name
        self.n = 3

    def __del__(self) -> None:
        print("other", self.name)


def grows(o: Own[Once]) -> Own[Once]:
    o.n += 1
    return o


def waits_end() -> None:
    w = Waits(3)
    print("waits", w.n)


def nocopy_class() -> None:
    o = Once(1)
    # Moved there and back, and it can still have another name.
    p = grows(o)
    q = p
    q.n += 1
    print("nocopy", p.n)


def named_other(c: bool) -> None:
    if c:
        r = other("a")
    else:
        r = other("b")
    print("named", r.n)


def readonly_end() -> None:
    e = Looks(4)
    e.n += 1


def nocopy_end() -> None:
    e = OnceEnds(6)
    f = e
    f.n += 1


def classes() -> None:
    waits_end()
    nocopy_class()
    named_other(True)
    readonly_end()
    nocopy_end()
