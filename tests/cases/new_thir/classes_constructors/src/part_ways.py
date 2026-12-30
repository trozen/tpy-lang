# Constructors with branches, loops and a `return`: a field gets its first value in one of them, or
# another one after the first.
from tpy import *


class Clamped:
    x: int32
    y: int32

    def __init__(self, x: int32) -> None:
        if x < 0:
            x = 0
        self.y = x * 2
        self.x = self.y + 1


class Late:
    n: int32
    big: int
    text: str
    raw: bytes

    def __init__(self, c: bool) -> None:
        # The warnings are wrong: both branches give the fields their values
        # (BUGS.md#split-warning-on-branch-assigned-field).
        if c:  # tpyc: warning(/field 'n' is not init/) warning(/field 'big' is not init/)
            self.n = 7
            self.big = 100000000000000000000
        else:
            self.n = 8
            self.big = 9
        self.text = "late"
        self.raw = b"raw"


class Early:
    n: int32
    name: str

    def __init__(self, n: int32) -> None:
        self.n = n
        self.name = "first"
        if n < 0:
            # The object is made all the same.
            return
        self.name = "second, long enough for the heap"
        self.n += 1


class Sum:
    total: int32
    text: str

    def __init__(self, n: int32) -> None:
        self.total = 0
        self.text = ""
        for i in range(n):
            if i == 3:
                break
            # A field that each round reads and changes.
            self.total += i
            self.text += "ab"


def branches() -> None:
    # The parameter gets another value before a field has one.
    print("Clamped", Clamped(-4).x)
    c = Clamped(4)
    c.x += c.y
    print("Clamped", c.x)
    # The branches give the same fields other values.
    a = Late(True)
    a.n += 1
    b = Late(False)
    print("Late", a.n)
    print("Late", a.big)
    print("Late", b.n)
    print("Late", b.big)
    print("Late", b.text)
    print("Late", b.raw)


def ways() -> None:
    branches()
    a = Early(-1)
    b = Early(1)
    a.n -= 1
    print("return", a.n)
    print("return", a.name)
    print("return", b.n)
    print("return", b.name)
    s = Sum(2)
    s.total += 100
    print("loop", s.total)
    print("loop", Sum(9).total)
    print("loop", s.text)
