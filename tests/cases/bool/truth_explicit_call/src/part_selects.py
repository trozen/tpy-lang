# The and/or of a truth test: a jump tests each operand once (`not` and
# `bool(...)` included), and a select tests its left operand once. CPython
# tests the chosen operand again under `bool(...)` / a used `not` (a
# documented difference), so those lines print results only; their
# `if`-form twin prints the count, which CPython makes once too.
from typing import Self
from tpy import int32, Own


# The C.__bool__ calls since the section's reset: a truth dunder reads its
# object.
calls: list[int32] = [0]


class C:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        calls[0] += 1
        return self.v


class D:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v


class Tok:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self: Own[Self]) -> bool:
        return self.v


def values(x: C, d: D) -> None:
    # a used `not` of a `not`, of a select, of a folded select
    calls[0] = 0
    print("select notnot", not not x, calls[0])  # tpyc: ok
    calls[0] = 0
    print("select trueand", not (True and x), calls[0])  # tpyc: ok
    print("select orfalse", bool(x or False))  # tpyc: ok
    print("select hetero", not (x or d), bool(x and d))  # tpyc: ok
    w = C(x.v)
    calls[0] = 0
    print("select ifform", 1 if (w or False) else 0,
          1 if not (w or d) else 0, calls[0])


def jumps(flag: bool, x: C, y: C) -> None:
    # a `not` inside a jump jumps: each operand once
    calls[0] = 0
    if flag and not (x or y):  # tpyc: ok
        print("select jump body")
    print("select jump", calls[0])


def chains(x: C, y: C, z: C) -> None:
    # a grouped select tests the selected operand again
    calls[0] = 0
    r = (x or y) or z  # tpyc: ok
    print("select grouped", r is x, calls[0])


def consuming(v: bool) -> int:
    a = Tok(True)
    b = Tok(True)
    c = Tok(v)
    # each consuming operand of a jump is tested (and taken) once
    if a and b and c:  # tpyc: ok
        return 1
    return 0


def main() -> None:
    values(C(True), D(False))
    values(C(False), D(True))
    jumps(True, C(False), C(False))
    chains(C(True), C(False), C(False))
    print("select consuming", consuming(False), consuming(True))
