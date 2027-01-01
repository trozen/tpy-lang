# A variable of a class through an object that a call gives: the call runs, once and in its turn.
from typing import ClassVar
from tpy import *


class Box:
    count: ClassVar[int32] = 1
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def give(b: Box, name: str) -> Box:
    print("give", name)
    b.n += 1
    return b


def number(name: str) -> int32:
    print("number", name)
    return 5


def twice(n: int32) -> int32:
    Box.count = n
    return n * 2


def main() -> None:
    b = Box(1)
    # The call runs before the variable is read.
    count = give(b, "a").count
    print("read:", count)
    print("read:", b.n)
    # Python runs the value first, then what the variable belongs to.
    give(b, "b").count = number("b")  # tpyc: warning(/via instance/)
    # Here first what it belongs to, and once.
    give(b, "c").count += number("c")  # tpyc: warning(/via instance/)
    print("written:", b.n)
    # The old value is read before the call that changes it.
    Box.count = 3
    print("changed:", Box.count + twice(4))
    print("changed:", Box.count)
    Box.count += twice(6)
    print("changed:", Box.count)
