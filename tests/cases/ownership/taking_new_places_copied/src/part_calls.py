# An argument handed to a TypedDict, a `Callable`, a `cast` or a bounded type
# parameter while something else still reaches its object.
from typing import Any, Callable, Iterable, Protocol, cast
from tpy import Own, int32

from fixtures import Count, D, P, W, fields, ident, one, show, take, twice


class Put(Protocol):
    def put(self, n: int32) -> None: ...


class Slot:
    f: Callable[[], int32]

    def __init__(self) -> None:
        self.f = one


def grab[I: Iterable[Own[P]]](ps: I) -> int32:
    t = 0
    for p in ps:
        p.v += 10
        t += p.v
    return t


class Sum[I: Iterable[Own[P]]]:
    n: int32

    def __init__(self, ps: I) -> None:
        self.n = 0
        for p in ps:
            p.v += 10
            self.n += p.v

    def add(self, ps: I) -> None:
        for p in ps:
            p.v += 10
            self.n += p.v

    def extend[J: Iterable[Own[P]]](self, ps: J) -> None:
        for p in ps:
            p.v += 10
            self.n += p.v


def typed_dict(p: P) -> None:
    d = D(p=p, n=1)  # tpyc: warning(/copies P into owned storage/)
    held = d["p"]
    held.v = 5
    q = P(1)
    e = D(p=q, n=1)  # tpyc: warning(/copies P into owned storage/)
    q.v = 9
    w = W(1)
    f = D(p=w.a, n=1)  # tpyc: warning(/copies P into owned storage/)
    w.a.v = 9
    # CPython: 5 9 9
    print("typed dict", p.v, e["p"].v, f["p"].v)


def keywords() -> None:
    p = P(1)
    fields(p=p, n=1)  # tpyc: warning(/copies P into owned storage/)
    # CPython: 101
    print("keywords", p.v)


def callables(flag: bool) -> None:
    c1 = Count()
    twice(c1)  # tpyc: warning(/copies Count into owned storage/)
    print("argument", c1.n)  # CPython: 2
    c2 = Count()
    f: Callable[[], int32] = c2  # tpyc: warning(/copies Count into owned storage/)
    f()
    print("local", c2.n)  # CPython: 1
    c3 = Count()
    f = c3  # tpyc: warning(/copies Count into owned storage/)
    f()
    print("rebound", c3.n)  # CPython: 1
    c4 = Count()
    s = Slot()
    s.f = c4  # tpyc: warning(/copies Count into field/)
    s.f()
    print("field", c4.n)  # CPython: 1
    c5 = Count()
    fs: list[Callable[[], int32]] = []
    fs.append(c5)  # tpyc: warning(/copies Count into owned storage/)
    fs[0]()
    print("element", c5.n)  # CPython: 1
    c6 = Count()
    g: Callable[[], int32] | None = c6  # tpyc: warning(/copies Count into owned storage/)
    if g is not None:
        g()
    print("optional", c6.n)  # CPython: 1
    c7 = Count()
    b = Count()
    h: Callable[[], int32] = b if flag else c7  # tpyc: warning(/copies Count into owned storage/)
    h()
    print("ternary", b.n, c7.n)  # CPython: 0 1


def casts() -> None:
    a: Any = P(1)
    q = cast(P, a)  # tpyc: warning(/copies P into owned storage/)
    q.v = 9
    take(cast(P, a))  # tpyc: warning(/copies P into owned storage/)
    # CPython: 59
    print("cast", show(a))


def bounds() -> None:
    ps = [P(1)]
    grab(ps)  # tpyc: warning(/copies P elements/)
    # CPython: 11
    print("bound", ps[0].v)
    s = Sum(ps)  # tpyc: warning(/copies P elements/)
    s.add(ps)  # tpyc: warning(/copies P elements/)
    s.extend(ps)  # tpyc: warning(/copies P elements/)
    # CPython: 41 93
    print("bound of a class and a method", ps[0].v, s.n)


def elements(ts: list[tuple[int32, P]]) -> None:
    xs = [t[1] for t in ts]  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 9
    d = {t[0]: t[1] for t in ts}  # tpyc: warning(/copies P into owned storage/)
    d[1].v += 1
    # CPython: 10
    print("element", ts[0][1].v)


def box[T](x: T) -> Any:
    return x  # tpyc: warning(/may copy T into Any/)


def box_put(x: Put) -> Any:
    return x  # tpyc: warning(/copies Put into Any/)


class Q(P):
    def put(self, n: int32) -> None:
        self.v = n


def show_q(a: Any) -> int32:
    if isinstance(a, Q):
        return a.v
    return -1


def boxes() -> None:
    p = Q(1)
    a = box(p)  # tpyc: ok
    b = box_put(p)  # tpyc: ok
    p.v = 5
    # CPython: 5 5
    print("box", show_q(a), show_q(b))


def borrowers() -> None:
    p = P(1)
    r = ident(p)
    # Nothing reads `p` again, and `r` still points at its object.
    d = D(p=p, n=1)  # tpyc: warning(/copies P into owned storage/)
    r.v = 9
    try:
        q = P(1)
    finally:
        pass
    s = ident(q)
    e = D(p=q, n=1)  # tpyc: warning(/copies P into owned storage/)
    s.v = 9
    # CPython: 9 9
    print("borrower", d["p"].v, e["p"].v)


def main() -> None:
    typed_dict(P(1))
    keywords()
    callables(False)
    casts()
    bounds()
    elements([(1, P(1))])
    boxes()
    borrowers()
