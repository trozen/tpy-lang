# A walrus on its way into a place that takes ownership, with a name still
# read afterwards: the place holds an object of its own.
from typing import Callable, Iterable
from tpy import Own, copy, int32

from fixtures import Count, D, E, P, fields, ident, take


def grab[I: Iterable[Own[P]]](ps: I) -> int32:
    t = 0
    for p in ps:
        p.v += 10
        t += p.v
    return t


def name_read() -> None:
    xs: list[P] = []
    p = P(1)
    xs.append(q := p)  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9
    # CPython: 9 9
    print("name", p.v, q.v)


def source_read() -> None:
    xs: list[P] = []
    p = P(1)
    xs.append(q := p)  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9
    # CPython: 9
    print("source", p.v)


def written_copy() -> None:
    xs: list[P] = []
    p = P(1)
    # The copy is `q`, and the list gets another.
    xs.append(q := copy(p))  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9
    # CPython: 1 9
    print("copy", p.v, q.v)


def new_value() -> None:
    xs: list[P] = []
    xs.append(q := P(1))  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9
    # CPython: 9
    print("new", q.v)


def parameter(p: P) -> None:
    xs: list[P] = []
    xs.append(q := p)  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9


def borrowed() -> None:
    xs: list[P] = []
    p = P(1)
    r = ident(p)
    xs.append(q := p)  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9
    # CPython: 9
    print("borrowed", r.v)


def tuple_part() -> None:
    xs: list[tuple[P, P]] = []
    p = P(1)
    r = P(2)
    # `r` is dead, `p` is not.
    xs.append((t := (p, r)))  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/) copy_gap(walrus-dead-names-copied, extra, TpyMethodCall.param 0 at 1)
    xs[0][0].v = 9
    # CPython: 9
    print("tuple", p.v)


def nested() -> None:
    xs: list[P] = []
    p = P(1)
    xs.append(a := (b := p))  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9
    # CPython: 9
    print("nested", b.v)


def argument() -> None:
    p = P(1)
    take(q := p)  # tpyc: warning(/copies P into owned storage/)
    # CPython: 51
    print("argument", q.v)


# The places without a coercion of their own speak for the binding too.
def new_places() -> None:
    p = P(1)
    d = D(p=(q := p), n=1)  # tpyc: warning(/^copies P into owned storage; use copy\(\)/)
    held = d["p"]
    held.v = 9
    # CPython: 9
    print("typed dict", q.v)
    r = P(1)
    fields(p=(s := r), n=1)  # tpyc: warning(/copies P into owned storage/)
    # CPython: 101
    print("keywords", s.v)
    c = Count()
    f: Callable[[], int32] = (g := c)  # tpyc: warning(/copies Count into owned storage/)
    f()
    # CPython: 1
    print("callable", g.n)
    e = E(1)
    try:
        raise (x := e)  # tpyc: warning(/copies E into owned storage/)
    except E as h:
        h.n = 9
    # CPython: 9
    print("raise", e.n)


# What is copied is each element, also where the name the walrus binds is
# dead.
def elements() -> None:
    ps = [P(1), P(2)]
    grab(qs := ps)  # tpyc: warning(/copies P elements/)
    # CPython: 11 12
    print("bound", qs[0].v, ps[1].v)
    xs: list[P] = []
    xs.extend(r := ps)  # tpyc: warning(/copies P elements/)
    xs[0].v = 5
    # CPython: 5
    print("extend", ps[0].v)


# With both names dead no one sees the copies, but they are made and said.
def dead_elements() -> None:
    ps = [P(1), P(2)]
    # CPython: 23
    print("dead bound", grab(qs := ps))  # tpyc: warning(/copies P elements/)


class W:
    pair: tuple[int32, P]

    def __init__(self, n: int32) -> None:
        self.pair = (n, P(0))


# The binding shares or takes `p`, and the tuple's copy speaks once.
def tuple_member() -> None:
    ts: list[tuple[P, int32]] = []
    p = P(1)
    ts.append(((q := p), 1))  # tpyc: warning(/^copies P into owned storage \(argument 'object' tuple element 0\)/)
    ts[0][0].v = 9
    w = W(0)
    r = P(1)
    w.pair = (1, (s := r))  # tpyc: warning(/^copies P into field \(tuple element 1\)/)
    w.pair[1].v = 9
    # CPython: 9 9
    print("tuple member", q.v, s.v)


def main() -> None:
    name_read()
    source_read()
    written_copy()
    new_value()
    p = P(1)
    parameter(p)
    # CPython: 9
    print("parameter", p.v)
    borrowed()
    tuple_part()
    nested()
    argument()
    new_places()
    elements()
    dead_elements()
    tuple_member()
