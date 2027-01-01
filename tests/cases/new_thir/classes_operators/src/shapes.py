# The classes with comparisons, which the parts share.
from tpy import *


class Point:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __eq__(self, other: "Point") -> bool:
        return self.n == other.n

    def __lt__(self, other: "Point") -> bool:
        return self.n < other.n

    def __le__(self, other: "Point") -> bool:
        return self.n <= other.n


class Text:
    s: str

    def __init__(self, s: str) -> None:
        self.s = s

    def __eq__(self, other: "Text") -> bool:
        return self.s == other.s

    def __ne__(self, other: "Text") -> bool:
        print("ne of", self.s)
        print("ne of", other.s)
        return True


def give(n: int32, name: str) -> Own[Point]:
    print("give", name)
    return Point(n)
