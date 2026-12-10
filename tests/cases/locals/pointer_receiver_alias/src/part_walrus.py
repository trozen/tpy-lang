# A walrus binds as the declaration of its target from the same source:
# pointer-receiver members, an Optional pointer from a global, an element
# of a nullable container, and `None`.
from __future__ import annotations
from tpy import int32
from fixtures import A, H, W, ptr, on


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


GR: Rec | None = Rec(7)


def walrus_wrapper(h: H) -> None:
    w = W(h)
    if (q := w.pp.a).n > 0:  # tpyc: ok
        q.n += 10
    print("walrus wrapper", h.a.n)


def walrus_ptr_member(h: H) -> None:
    if (o := ptr(h).o) is not None:  # tpyc: ok
        o.n += 1000
    print("walrus ptr member", on(h))


def walrus_global() -> int32:
    if (r := GR) is not None:  # tpyc: ok
        r.n += 10
        return r.n
    return -1


def walrus_elem(xs: list[Rec | None]) -> int32:
    if (r := xs[0]) is not None:  # tpyc: ok
        r.n += 10
        return r.n
    return 0


def walrus_none(c: bool) -> int32:
    r: Rec | None = Rec(1)
    if c and (r := None) is None:  # tpyc: ok
        return 0
    return r.n if r is not None else -1


class Bumper:
    k: int32

    def __init__(self) -> None:
        self.k = 100

    def bump(self, h: H) -> None:
        # Method: a walrus of a member through a pointer.
        if (o := ptr(h).o) is not None:  # tpyc: ok
            o.n += self.k


class Taker:
    v: int32

    def __init__(self, h: H) -> None:
        self.v = -1
        # Constructor: the same walrus.
        if (o := ptr(h).o) is not None:  # tpyc: ok
            o.n += 2
            self.v = o.n


def main() -> None:
    h = H(1)
    walrus_wrapper(h)
    walrus_ptr_member(h)
    print("walrus global", walrus_global(), GR.n if GR is not None else -1)
    xs: list[Rec | None] = [Rec(4)]
    n = walrus_elem(xs)
    e = xs[0]
    print("walrus elem", n, e.n if e is not None else -1)
    print("walrus none", walrus_none(True), walrus_none(False))
    Bumper().bump(h)
    print("walrus method", on(h))
    t = Taker(h)
    print("walrus ctor", t.v, on(h))
