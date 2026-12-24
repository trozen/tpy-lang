# Elements handed over by a bound or a loop: a copy is reported once, where the
# list something else still reaches meets the bound, not where it is passed on.
from typing import Iterable
from tpy import Own, int32

from fixtures import D, P


def grab[I: Iterable[Own[P]]](ps: I) -> int32:
    t = 0
    for p in ps:
        p.v += 10
        t += p.v
    return t


def once[J: Iterable[Own[P]]](ps: J) -> int32:
    return grab(ps)  # tpyc: ok copy_gap(bounded-param-passed-on-lent, unknown, TpyCall.param 0)


# Only the last pass is the one the bound hands over: another reads the
# elements again afterwards.
def twice[J: Iterable[Own[P]]](ps: J) -> int32:
    t = grab(ps)  # tpyc: warning(/copies P elements/) copy_gap(bounded-param-passed-on-lent, unknown, TpyCall.param 0)
    return t + grab(ps)  # tpyc: ok copy_gap(bounded-param-passed-on-lent, unknown, TpyCall.param 0)


# A bound without `Own` hands nothing over.
def lent[J: Iterable[P]](ps: J) -> int32:
    return grab(ps)  # tpyc: warning(/copies P elements/) copy_gap(bounded-param-passed-on-lent, unknown, TpyCall.param 0)


# The iterator is dead, the list it lends from is not.
def last_iterator(ps: list[P]) -> None:
    it = reversed(ps)
    qs = list(it)  # tpyc: warning(/copies P elements/)
    qs[0].v = 9
    # CPython: 9
    print("iterator", ps[0].v)


class H:
    p: P

    def __init__(self) -> None:
        self.p = P(0)


# The nested def hands back the caller's list.
def nested_result(xs: list[P]) -> None:
    def same(x: list[P]) -> list[P]:
        return x

    grab(same(xs))  # tpyc: warning(/copies P elements/)


# The parameter owns the list and its elements, and lends neither.
def whole(xs: list[Own[int32]]) -> Own[list[Own[int32]]]:
    return xs  # tpyc: warning(/copies list\[Own\[int32\]\] into owned storage/)


def loops(ps: list[P]) -> None:
    h = H()
    for p in ps:
        h.p = p  # tpyc: warning(/copies P into field/)
        d = D(p=p, n=1)  # tpyc: warning(/copies P into owned storage/)
        held = d["p"]
        held.v += 5
    h.p.v = 9
    qs = [P(1)]
    ds = [D(p=q, n=1) for q in qs]  # tpyc: warning(/copies P into owned storage/)
    qs[0].v = 9
    first = ds[0]
    held = first["p"]
    # CPython: 9 9
    print("loop", ps[0].v, held.v)


def main() -> None:
    ps = [P(1)]
    a = once(ps)  # tpyc: warning(/copies P elements/)
    # CPython: 11 11
    print("passed on", a, ps[0].v)
    b = twice(ps)  # tpyc: warning(/copies P elements/)
    # CPython: 52 31
    print("passed on twice", b, ps[0].v)
    c = lent(ps)  # tpyc: ok
    # CPython: 41 41
    print("lent", c, ps[0].v)
    nested_result(ps)
    # CPython: 51
    print("nested result", ps[0].v)
    ns = [1]
    ms = whole(ns)
    ms.append(9)
    # CPython: 2 2
    print("whole", len(ns), len(ms))
    loops([P(1)])
    last_iterator([P(1)])
