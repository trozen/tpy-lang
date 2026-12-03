# The record shapes every section reads through: a narrowed Optional link
# (`h.o`), plain links (`h.m`, `t.h`, `x.t`) and a generic link (`g.g`, generic).
from tpy import int32


class Inner:
    def __init__(self, v: int32) -> None:
        self.v = v


class Mid:
    q: Inner | None
    r: Inner
    n: int32 | None
    xs: list[int32] | None
    ys: list[int32]
    big: int | None
    s: str | None

    def __init__(self, v: int32) -> None:
        self.q = Inner(v)
        self.r = Inner(v + 10)
        self.n = v
        self.xs = [v]
        self.ys = [v]
        self.big = 123456789012345678901
        self.s = "leaf"


class Holder:
    o: Mid | None
    m: Mid

    def __init__(self, v: int32) -> None:
        self.o = Mid(v)
        self.m = Mid(v + 100)


class Top:
    h: Holder

    def __init__(self, v: int32) -> None:
        self.h = Holder(v)


class Root:
    t: Top

    def __init__(self, v: int32) -> None:
        self.t = Top(v)


class GMid[T]:
    n: T | None
    q: Inner | None

    def __init__(self, v: int32) -> None:
        self.n = None
        self.q = Inner(v)


class GHolder:
    g: GMid[int32]

    def __init__(self) -> None:
        self.g = GMid[int32](3)
