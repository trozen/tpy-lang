# Parameters, results, comparisons and `len` of bytes.
from tpy import *


def plain(s: bytes) -> bytes:
    # What a function gives is always a value of its own.
    return s


def joined(a: bytes, b: bytes, end: bytes = b"!") -> bytes:
    return a + b", " + b + end


def longest(a: bytes, b: bytes) -> bytes:
    if len(a) < len(b):
        return b
    return a


def padded(s: bytes, n: int32) -> bytes:
    # A parameter that is stored to: it starts with a copy of what it is given.
    while len(s) < n:
        s = b"." + s
    return s


def chosen(s: bytes, other: bytes, c: bool) -> bytes:
    # It only looks at another value, so it needs none of its own.
    if c:
        s = other
    return s


def compared(a: bytes, b: bytes):
    print(a == b)
    print(a != b)
    print(a < b)
    print(a <= b)
    print(a > b)
    print(a >= b)


def between(s: bytes) -> bool:
    # The middle runs once and is compared twice.
    return b"b" <= s + b"" < b"d"


def core():
    print(plain(b"given back"))
    print(joined(b"the first of the two", b"and the second"))
    print(joined(b"a", end=b"?", b=b"the second one is written last"))
    print(longest(b"short", b"the longer one of the two"))
    print(padded(b"filled up", 20))
    print(chosen(b"the one that is given", b"the other one of the two", True))
    print(chosen(b"the one that is given", b"the other one of the two", False))
    compared(b"a text", b"a text")
    compared(b"a text", b"a text that goes on")
    compared(b"b", b"a")
    # A byte from 128 on is no negative number.
    compared(b"\x7f", b"\x80")
    print(between(b"c"))
    print(between(b"d"))
    print(len(b"") + len(b"abc") + len(plain(b"four")))
    # Nobody uses the result.
    plain(b"nobody") + b"listens"
