# The value of an argument, of each type: nothing changes the variable that it is read from, so
# nothing is copied.
from tpy import *
from bm import pair, same, show


def whole(n: int) -> int:
    show(n)
    show(n + 1)
    return same(n)


def small(n: int32, b: bool, x: float) -> bool:
    show(n)
    show(x)
    show(not b)
    return same(b)


def text(s: str) -> str:
    t = s + ", longer"
    show(s)
    show(t)
    pair(t, s + "!")
    return same(t)


def of_bytes(b: bytes) -> bytes:
    c = b + b", longer"
    show(b)
    show(c)
    pair(c, b + b"!")
    return same(c)


def types():
    print("types")
    print(whole(5))
    print(small(6, True, 1.5))
    print(text("a text"))
    print(of_bytes(b"some bytes"))
