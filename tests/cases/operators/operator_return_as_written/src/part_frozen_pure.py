# The same for the methods whose `self` is readonly by the class or by
# @pure: the return type is as written.
from __future__ import annotations
from dataclasses import dataclass
from tpy import Own, int32, pure, readonly


class Point:
    def __init__(self, x: int32) -> None:
        self.x = x

    def __eq__(self, o: Point) -> bool:
        return self.x == o.x

    def __hash__(self) -> int:
        return hash(self.x)


ORIGIN = Point(0)


@dataclass(frozen=True)
class Line:
    a: Point

    # frozen: its own field is lent readonly
    def start(self) -> readonly[Point]:
        return self.a  # tpyc: ok

    # frozen_fresh: a new value
    def moved(self) -> Own[Point]:
        return Point(self.a.x + 1)

    # frozen_global: nothing of `self`
    def origin(self) -> Point:
        return ORIGIN  # tpyc: ok


class Shape:
    p: Point

    def __init__(self) -> None:
        self.p = Point(7)

    # pure: its own field is lent readonly
    @pure
    def at(self) -> readonly[Point]:
        return self.p  # tpyc: ok

    # pure_global: nothing of `self`
    @pure
    def origin(self) -> Point:
        return ORIGIN  # tpyc: ok


def main() -> None:
    line = Line(Point(3))
    s = line.start()
    print("frozen", s.x)
    m = line.moved()
    m.x += 1
    print("frozen_fresh", m.x, line.a.x)
    o = line.origin()
    o.x += 1  # tpyc: ok
    print("frozen_global", ORIGIN.x)
    shape = Shape()
    a = shape.at()
    shape.p.x += 1
    print("pure", a.x)
    g = shape.origin()
    g.x += 1  # tpyc: ok
    print("pure_global", ORIGIN.x)
