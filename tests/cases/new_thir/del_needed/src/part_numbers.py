# The same for an `int` and for bytes, also where a loop counts by them, and in a constructor.
from tpy import *


# What the values are stored to.
class Kept:
    big: int
    raw: bytes
    name: str

    def __init__(self) -> None:
        self.big = 0
        self.raw = b""
        self.name = ""


class Ends:
    big: int
    raw: bytes

    def __init__(self, n: int) -> None:
        self.big = n
        self.raw = b"bytes, long enough for the heap"

    def __del__(self) -> None:
        print("end", self.big)
        print("end", self.raw)


class Plain:
    big: int
    raw: bytes

    def __init__(self, n: int) -> None:
        self.big = n
        self.raw = b"bytes, long enough for the heap"


def fields(k: Kept) -> None:
    e = Ends(10 ** 30)
    # Both are read at the end: copied.
    k.big = e.big
    k.raw = e.raw
    print("fields", k.big)
    print("fields", k.raw)


def plain(k: Kept) -> None:
    p = Plain(10 ** 30)
    # Both moved.
    k.big = p.big
    k.raw = p.raw
    print("plain", k.big)
    print("plain", k.raw)


def stop() -> None:
    # The object is gone before the first round, and its end still has the number.
    for i in range(Ends(2).big):
        print("stop", i)


def all_three() -> None:
    for i in range(Ends(1).big, Ends(6).big, Ends(3).big):
        print("all three", i)


def of_a_name() -> None:
    e = Ends(2)
    # The object ends after the loop and needs it then: copied.
    for i in range(e.big):
        print("of a name", i)


def plain_ranges(k: int) -> None:
    # Nobody needs the number but the loop: moved, out of an object without a name, a field and a
    # variable.
    for i in range(Plain(1).big):
        print("plain", i)
    p = Plain(1)
    for i in range(p.big):
        print("plain", i)
    n = k + 1
    for i in range(n):
        print("plain", i)


def still_needed(k: int) -> None:
    n = k + 1
    # Read later: copied.
    for i in range(n):
        print("later", i)
    # Changed in the loop, which goes on by the old number.
    for i in range(n):
        n += 1
        print("changed", i * 10 + n)


def one_by_one(k: int) -> None:
    # Each bound has its own number before the next is worked out, so the last one is moved.
    p = Plain(k)
    for i in range(p.big - 1, p.big):
        print("one by one", i)
    n = k + 1
    for i in range(0, n + 1, n):
        print("one by one", i)
    # The same number twice and three times, and as the variable of the loop.
    n = k + 1
    for i in range(n, n):
        print("never", i)
    n = k + 1
    for i in range(n, n + n, n):
        print("one by one", i)
    n = k + 1
    for n in range(n):
        print("one by one", n)


class Made:
    name: str
    n: int32

    def __init__(self, s: str, n: int32, k: Kept) -> None:
        self.name = s + "!"
        # Moved: a constructor does not end its own object, also where the sum fails.
        t = self.name
        self.n = n + 1
        self.name = t + "?"
        # The object ends later and needs this one: copied.
        k.name = self.name

    def __del__(self) -> None:
        print("end", self.name)


def constructor(k: Kept) -> None:
    m = Made("a text that is long enough for the heap", 1, k)
    print("constructor", k.name)
    print("constructor", m.n)


def numbers() -> None:
    k = Kept()
    fields(k)
    plain(k)
    stop()
    all_three()
    of_a_name()
    plain_ranges(0)
    still_needed(1)
    one_by_one(2)
    constructor(k)
