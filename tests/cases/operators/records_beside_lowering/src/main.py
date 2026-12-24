# One shape of each defect in `EXCEPTIONS` (tests/lowered_operations.py), with
# values whose result is CPython's: a fix fails the check, not the output.
from typing import Iterator
from tpy import int32, float64


class A:
    n: int32

    def __init__(self, n: int32):
        self.n = n

    def __eq__(self, o: "A") -> bool:
        return self.n == o.n

    def __lt__(self, o: "A") -> bool:
        return self.n < o.n

    def __gt__(self, o: "A") -> bool:
        return self.n > o.n


class B(A):  # tpyc: warning(/hides 'A.__gt__'/)
    def __gt__(self, o: A) -> bool:
        return self.n > o.n


# Python asks `b.__gt__(a)` in both.
def beside_optional(a: A, b: B | None) -> bool:
    return b is not None and a < b  # tpyc: warning(/'B' passed as 'A'/)


def in_tuples(a: A, b: B) -> bool:
    return (a, 0) < (b, 0)


class Temp:
    n: int32

    def __init__(self, n: int32):
        self.n = n

    def __lt__(self, o: "Temp | Other") -> bool:
        if isinstance(o, Temp):
            return self.n < o.n
        return self.n < o.n

    def __gt__(self, o: "Temp | Other") -> bool:
        if isinstance(o, Temp):
            return self.n > o.n
        return self.n > o.n


class Other:
    n: int32

    def __init__(self, n: int32):
        self.n = n

    def __lt__(self, o: Temp) -> bool:
        return self.n < o.n


# Python asks `u.__lt__(t)`.
def union_left(u: Temp | Other, t: Temp) -> bool:
    return u < t


# Python runs the inherited `int.__ne__`.
class Id(int):  # tpyc: warning(/hides 'int.__eq__'/)
    def __eq__(self, o: int) -> bool:
        return False


# Python runs the inherited `int.__gt__`, the lowering `y.__lt__(x)`.
class Rank(int):  # tpyc: warning(/hides 'int.__lt__'/)
    def __lt__(self, o: int) -> bool:
        return o.__gt__(self)


def two_ranks(x: Rank, y: Rank) -> bool:
    return x > y  # tpyc: warning(/'Rank' passed as 'int'/)


# C++ compares two doubles.
def beside_float(i: int, f: float64) -> bool:
    return i == f


class Steps:
    n: int32

    def __init__(self, n: int32):
        self.n = n

    def __iter__(self) -> "Steps":
        return self

    def __next__(self) -> int32:
        if self.n == 0:
            raise StopIteration
        self.n -= 1
        return self.n


# A generator's loop steps `s` without calling its `__iter__`.
def framed(s: Steps) -> Iterator[int32]:
    for n in s:
        yield n


# Its `__iter__` is `Steps.__iter__`, not one of its own.
class Slow(Steps):  # tpyc: warning(/hides 'Steps.__next__'/) warning(/hides 'Steps.__iter__'/)
    def __next__(self) -> int32:
        if self.n == 0:
            raise StopIteration
        self.n -= 1
        return self.n * 10


# Its `__iter__` returns another object of its class.
class Ring:
    steps: list["Ring"]
    n: int32

    def __init__(self, n: int32):
        self.steps = []
        self.n = n

    def __iter__(self) -> "Ring":
        return self.steps[0]

    def __next__(self) -> int32:
        if self.n == 0:
            raise StopIteration
        self.n -= 1
        return self.n


def main() -> None:
    print("optional", beside_optional(A(1), B(2)))
    print("tuples", in_tuples(A(1), B(2)))
    print("union left", union_left(Other(1), Temp(2)))
    print("not equal", Id(3) != 4)
    print("ranks", two_ranks(Rank(3), Rank(2)))
    print("float", beside_float(3, 3.0), beside_float(3, 3.5))
    print("framed", list(framed(Steps(2))))
    print("inherited", [n for n in Slow(2)])
    ring = Ring(9)
    ring.steps.append(Ring(2))
    print("other", [n for n in ring])


main()
