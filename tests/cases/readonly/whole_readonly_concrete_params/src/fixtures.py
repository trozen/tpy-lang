# Types and @readonly callees the sections of whole_readonly_concrete_params share.
from tpy import readonly, int32


class P:
    def __init__(self, w: int32, h: int32) -> None:
        self.w = w
        self.h = h


class Q(P):
    pass


class Cell:
    def __init__(self, v: int32) -> None:
        self.v = v


@readonly
def area(p: P) -> int32:
    return p.w * p.h


@readonly
def same(p: P) -> readonly[P]:
    return p


@readonly
def total(cs: list[Cell]) -> int32:
    s = 0
    for c in cs:
        s += c.v
    return s
