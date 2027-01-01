# Comparisons that the method of the right one answers, and those with a number.
from shapes import give
from tpy import *


class Down:
    # Of the comparisons for an order it has `>` and `>=` alone, so `a < b` is `b > a`.
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __gt__(self, other: "Down") -> bool:
        print("gt", self.n)
        return self.n > other.n

    def __ge__(self, other: "Down") -> bool:
        print("ge", self.n)
        return self.n >= other.n

    def __eq__(self, other: int32) -> bool:
        print("eq", self.n)
        return self.n == other


def make(n: int32) -> Own[Down]:
    print("make", n)
    return Down(n)


def number(n: int32) -> int32:
    print("number", n)
    return n


def main() -> None:
    a = Down(1)
    b = Down(2)
    x = a < b
    print("less:", x)
    x = a <= b
    print("less:", x)
    # The operands still run from left to right.
    x = make(4) < make(3)
    print("less:", x)
    x = a < b <= make(2)
    print("less:", x)
    b.n = 1
    x = a < b
    print("less:", x)
    x = a == 1
    print("number:", x)
    x = make(5) != number(6)
    print("number:", x)
    # The number stands first and runs first.
    x = number(7) == make(7)
    print("number:", x)
    x = give(3, "point").n >= b.n
    print("number:", x)
