# Defaults of parameters that are constants: C++ has them by name, and so has a call that leaves
# one out.
from __future__ import annotations
from typing import Final
from tpy import *
import units.lengths
from units import METER as KILO

BASE: Final[int32] = 3
WHOLE: Final[int] = 40
BIG: Final[int] = 100000000000000000000000
NAME: Final = "name, long enough for the heap"
ON: Final = True


def plain(n: int32 = BASE, s: str = NAME) -> int32:
    print("plain", s)
    return n


def others(a: int32 = KILO, b: int32 = units.lengths.INCH) -> int32:
    return a + b


def converted(wide: int64 = BASE, share: float = BASE) -> float:
    return wide / 2 + share


def valued(less: int32 = -BASE, small: int8 = BASE, few: int32 = WHOLE) -> int32:
    # Each is written as its value.
    if small == 3:
        few += 1
    return few + less


def hidden(BASE: int32, n: int32 = BASE) -> int32:
    # Inside the function, and in its C++ declaration, the name is the parameter's.
    return BASE * 100 + n


def by_name(a: int32, *, b: int32 = BASE, c: int32) -> int32:
    # C++ has no default before a parameter without one.
    return a * 100 + b * 10 + c


def switched(n: int32, on: bool = ON) -> int32:
    if on:
        n += 1
    return n


def grown(x: int = BIG, s: str = NAME) -> int:
    # The parameter changes, never the constant.
    x += 1
    s += "!"
    print("grown", s)
    return x


class Counter:
    n: int32

    def __init__(self, n: int32 = BASE) -> None:
        self.n = n

    def above(self, by: int32 = BASE) -> int32:
        self.n += by
        return self.n

    # From here on the name is the class's own.
    BASE: Final[int32] = 50

    def below(self, by: int32 = BASE) -> int32:
        self.n += by
        return self.n

    def named(self, *, by: int32 = BASE, twice: bool = ON) -> int32:
        self.n += by
        if twice:
            self.n += by
        return self.n


class Keyed:
    n: int32

    # By name only, one of them the constant of another class.
    def __init__(self, *, n: int32 = Counter.BASE, by: int32 = BASE) -> None:
        self.n = n * by


def main() -> None:
    n = plain()
    n += plain(1, "given")
    n += plain(s="given")
    print("plain", n)
    print("others", others())
    print("converted", converted())
    print("valued", valued())
    print("hidden", hidden(7))
    print("by_name", by_name(1, c=2))
    print("switched", switched(1) * 10 + switched(1, False))
    first = grown()
    second = grown()
    print("grown", first)
    print("grown", second)
    c = Counter()
    print("above", c.above())
    print("below", c.below())
    print("below", c.n)
    print("named", c.named())
    print("named", c.named(twice=False))
    print("keyed", Keyed().n + Keyed(by=2).n)
