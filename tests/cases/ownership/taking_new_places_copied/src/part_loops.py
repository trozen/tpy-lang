# The variable of a loop or comprehension, read for the last time: whether
# something else still holds its object is not known, so each place that copies
# it says so. Each section writes through one of the two after the store.
from typing import Iterator
from tpy import Own, Ptr, int32

from fixtures import D, P


class H:
    p: P
    r: Ptr[P]

    def __init__(self) -> None:
        self.p = P(0)
        self.r = self.p


def make() -> Own[list[P]]:
    return [P(1)]


# These lists hold the objects of `ps`.
def shared_elements(ps: list[P]) -> None:
    h = H()
    qs = ps.copy()
    for p in qs:
        h.p = p  # tpyc: warning(/copies P into field/)
    h.p.v = 9
    # CPython: 9
    print("copied list", ps[0].v)
    for p in ps[::2]:
        h.p = p  # tpyc: warning(/copies P into field/)
    h.p.v = 10
    # CPython: 10
    print("slice", ps[0].v)
    rs = ps + ps
    for p in rs:
        d = D(p=p, n=1)  # tpyc: warning(/copies P into owned storage/)
        held = d["p"]
        held.v = 11
    # CPython: 11
    print("concatenation", ps[0].v)
    us = ps.copy()
    ts: list[tuple[P, int32]] = [(p, 1) for p in us]  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/)
    ts[0][0].v = 12
    # CPython: 12
    print("comprehension", ps[0].v)


# The consumer still holds what was yielded.
def yielded(h: H) -> Iterator[P]:
    for p in make():
        yield p
        h.p = p  # tpyc: warning(/copies P into field/)
        yield h.p


def after_yield() -> None:
    h = H()
    kept = H()
    first = True
    for p in yielded(h):
        if first:
            kept.r = p
            first = False
        else:
            kept.r.v = 9
            # CPython: 9 9
            print("yielded", h.p.v, p.v)


def pointer_field() -> None:
    h = H()
    for q in make():
        h.r = q
        h.p = q  # tpyc: warning(/copies P into field/)
        h.r.v = 9
    # CPython: 9
    print("pointer field", h.p.v)


# Nothing else holds these: the copy is one no one sees, said all the same.
def dying_list() -> None:
    h = H()
    for p in make():
        h.p = p  # tpyc: warning(/copies P into field/)
    for p in make():
        d = D(p=(q := p), n=1)  # tpyc: warning(/copies P into owned storage/)
        print("dying list", h.p.v, d["p"].v)


def main() -> None:
    shared_elements([P(1)])
    after_yield()
    pointer_field()
    dying_list()
