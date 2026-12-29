# Parameters, results, comparisons and `len` of texts.
from tpy import *


def plain(s: str) -> str:
    # What a function gives is always a text of its own.
    return s


def joined(a: str, b: str, end: str = "!") -> str:
    return a + ", " + b + end


def longest(a: str, b: str) -> str:
    if len(a) < len(b):
        return b
    return a


def padded(s: str, n: int32) -> str:
    # A parameter that is stored to: it starts with a copy of what it is given.
    while len(s) < n:
        s = "." + s
    return s


def chosen(s: str, other: str, c: bool) -> str:
    # It only looks at another text, so it needs none of its own.
    if c:
        s = other
    return s


def compared(a: str, b: str):
    print(a == b)
    print(a != b)
    print(a < b)
    print(a <= b)
    print(a > b)
    print(a >= b)


def between(s: str) -> bool:
    # The middle runs once and is compared twice.
    return "b" <= s + "" < "d"


def core():
    print(plain("given back"))
    print(joined("the first of the two", "and the second"))
    print(joined("a", end="?", b="the second one is written last"))
    print(longest("short", "the longer one of the two"))
    print(padded("filled up", 20))
    print(chosen("the one that is given", "the other one of the two", True))
    print(chosen("the one that is given", "the other one of the two", False))
    compared("a text", "a text")
    compared("a text", "a text that goes on")
    compared("b", "a")
    # By the number of each character, as Python does it.
    compared("Z", "a")
    print(between("c"))
    print(between("d"))
    print(len("") + len("abc") + len(plain("four")))
    # Nobody uses the result.
    plain("nobody") + "listens"
