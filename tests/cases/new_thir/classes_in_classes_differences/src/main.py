# Where objects do something else than under CPython: one that is replaced or copied while it has
# another name, one in a field that nothing has set, and one that is tested once, not twice.
from typing import ClassVar
from tpy import *
import part_unset


class Point:
    x: int
    name: str

    def __init__(self, x: int, name: str) -> None:
        self.x = x
        self.name = name


class Line:
    a: Point
    b: Point

    def __init__(self, x: int) -> None:
        self.a = Point(x, "a, long enough for the heap")
        self.b = Point(x + 1, "b, long enough for the heap")


def show(p: Point) -> None:
    print("show", p.x)
    print("show", p.name)


def replaced() -> None:
    line = Line(1)
    p = line.a
    # `p` is the name of the place, which has another object from here on.
    line.a = Point(5, "new")  # tpyc: warning(/Mutation of 'line.a' while/)
    show(p)


def copied() -> None:
    line = Line(1)
    other = Line(10)
    # Both lines go on, so each has an object of its own.
    line.a = other.b  # tpyc: warning(/copies Point into field/)
    line.a.x += 100
    show(line.a)
    show(other.b)
    p = Point(20, "own")
    line.b = p  # tpyc: warning(/copies Point into field/)
    p.x += 1
    show(line.b)


def rounds() -> None:
    before = Point(0, "none")
    p = Point(1, "first")
    for i in range(2):
        before = p
        # The place has another object from here on, for `before`, too.
        p = Point(10 + i, "of a round")  # tpyc: warning(/'before' will not keep the object/)
    before.x += 100
    show(p)


def larger(a: Point, b: Point) -> Point:
    if a.x > b.x:
        return a
    return b


def kept() -> None:
    p = Point(0, "none")
    for i in range(3):
        # The object of the first round is the largest. It would have to stay beside the new one.
        p = larger(p, Point(5 - i, "of a round"))  # tpyc: warning(/Result borrows from temp/)
    show(p)


def given(line: Line) -> Own[Point]:
    return line.a  # tpyc: warning(/copies Point/)


class Keeps:
    # Its getter takes the key over.
    last: Point

    def __init__(self) -> None:
        self.last = Point(0, "none")

    @readonly(False)
    def __getitem__(self, k: Own[Point]) -> int:
        self.last = k
        self.last.x += 1
        return self.last.x


def keys() -> None:
    d = Keeps()
    k = Point(5, "key")
    # `k` is still needed, so the getter gets an object of its own.
    print("key", d[k])  # tpyc: warning(/copies Point into owned storage/)
    show(k)


class Once:
    # True the first time only.
    tests: ClassVar[int32] = 0

    def __bool__(self) -> bool:
        Once.tests += 1
        return Once.tests == 1


def tested() -> None:
    p = Once()
    # CPython tests what `p or p` gives a second time, and that is false
    # (BUGS.md#bool-select-tests-selected-once).
    print("tested", bool(p or p))
    print("tested", Once.tests)
    Once.tests = 0
    print("tested", not (p or p))


def main() -> None:
    part_unset.main()
    tested()
    replaced()
    copied()
    rounds()
    kept()
    keys()
    line = Line(7)
    p = given(line)
    p.x += 1
    show(line.a)
    show(p)


main()
