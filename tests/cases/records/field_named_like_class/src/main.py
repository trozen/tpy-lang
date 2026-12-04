# A plain record with a field named like its class keeps no declared default
# constructor (C++ forbids that member once one is declared), so every read of
# the field reaches the record's own member.
from typing import Callable

from tpy import int32

import part_positions


class Point:
    Point: int32 = 7  # the field named like its class


class struct_:
    struct: int32 = 4  # escaped to `struct_` in C++, the class's own name


class Q(Point):
    Point_: int32 = 100  # a distinct field; never aliases the base's `Point`


class Op:
    Op: Callable[[int32], int32] | None = None


def twice(x: int32) -> int32:
    return x * 2


def bump(p: Point) -> None:  # tpyc: mir(covered)
    p.Point += 10  # mutated through the parameter


def main() -> None:
    p = Point()
    bump(p)  # tpyc: ok
    print("param:", p.Point)  # the caller observes the callee's write
    s = struct_()
    s.struct += 1  # tpyc: ok
    print("keyword:", s.struct)
    q = Q()
    q.Point = 1  # tpyc: ok
    print("subclass:", q.Point, q.Point_)
    match p:
        case Point(Point=17):  # tpyc: ok
            print("match: 17")
        case _:
            print("match: other")
    o = Op()
    o.Op = twice
    if o.Op is not None:
        print("callable:", o.Op(3))  # tpyc: ok
    part_positions.main()


main()
