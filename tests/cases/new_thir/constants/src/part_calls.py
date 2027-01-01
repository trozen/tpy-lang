# Constants beside calls that change variables: nothing is copied, as no call changes a constant.
from typing import ClassVar, Final
from tpy import *

BIG: Final[int] = 100000000000000000000000
NAME: Final = "name, long enough for the heap"


class Count:
    changing: ClassVar[int] = 1


def bump() -> int:
    Count.changing += 1
    return Count.changing


def total(a: int, b: int, c: int) -> int:
    return a + b + c


def texts() -> str:
    # The variable looks at the constant until it is changed.
    t = NAME
    t += "!"
    return t


def grown(x: int) -> int:
    x += 1
    return x


def main() -> None:
    print("total", total(BIG, bump(), BIG))
    print("changing", total(Count.changing, bump(), BIG))
    print("texts", texts())
    print("texts", NAME)
    print("grown", grown(BIG))
    print("grown", grown(BIG))
    b = BIG
    b += 1
    print("local", b)
    print("local", BIG)
