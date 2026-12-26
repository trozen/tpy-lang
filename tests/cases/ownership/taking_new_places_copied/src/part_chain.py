# A chained store hands one value to several targets: each that keeps an
# object of its own copies it, at its own target, but for the last where the
# value is new. CPython shares the one object.
from typing import Callable
from tpy import Own, Ptr, int32

from fixtures import Count, P, one


class H:
    a: P
    b: P
    c: P
    t: tuple[P, int32]

    def __init__(self) -> None:
        self.a = P(0)
        self.b = P(0)
        self.c = P(0)
        self.t = (P(0), 0)


class Node:
    ptr: Ptr[P]
    a: P

    def __init__(self, ptr: Ptr[P]) -> None:
        self.ptr = ptr
        self.a = P(0)


class Prop:
    _x: P

    def __init__(self) -> None:
        self._x = P(0)

    @property
    def x(self) -> P:
        return self._x

    @x.setter
    def x(self, v: Own[P]) -> None:
        self._x = v


# The targets stand on lines of their own to pin that each is named.
def each_target(h: H, p: P) -> None:
    (h.a  # tpyc: warning(/^each place gets its own copy of P; create a separate value for each$/)
     ) = h.b = p  # tpyc: warning(/each place gets its own copy of P/)
    h.a.v = 9
    # CPython: 9 9
    print("borrowed", h.b.v, p.v)


def new_value(h: H) -> None:
    h.a = h.b = h.c = P(1)  # tpyc: warning(/each place gets its own copy of P/)
    h.a.v = 9
    # CPython: 9 9
    print("new", h.b.v, h.c.v)


# The local is an owner beside the field.
def with_local(h: H) -> None:
    q = h.a = P(1)  # tpyc: warning(/each place gets its own copy of P/)
    q.v = 9
    # CPython: 9
    print("local", h.a.v)


# One owner beside a name for the caller's object, and beside a pointer to
# it: the text of a single place.
def one_owner(h: H, p: P, q: P) -> None:
    r = h.a = p  # tpyc: warning(/copies P into field; use copy\(\)/)
    r.v = 9
    n = Node(q)
    n.ptr = n.a = q  # tpyc: warning(/copies P into field; use copy\(\)/)
    n.ptr.v = 9
    # CPython: 9 9
    print("one owner", h.a.v, n.a.v)


def other_targets(h: H, k: H, p: P) -> None:
    s = Prop()
    s.x = h.a = P(1)  # tpyc: warning(/each place gets its own copy of P/)
    s.x.v = 9
    xs = [P(0)]
    d = {1: P(0)}
    d[1] = xs[0] = p  # tpyc: warning(/each place gets its own copy of P/)
    d[1].v = 9
    # CPython: 9 9
    print("setter and element", h.a.v, xs[0].v)
    h.t = k.t = (p, 1)  # tpyc: warning(/each place gets its own copy of P/)
    h.t[0].v = 9
    # CPython: 9
    print("tuple", k.t[0].v)


class Slots:
    f: Callable[[], int32]
    g: Callable[[], int32]

    def __init__(self) -> None:
        self.f = one
        self.g = one


# A class object at a `Callable`: each target holds an object of its own.
def callables(s: Slots, flag: bool) -> None:
    a = Count()
    s.f = s.g = a  # tpyc: warning(/each place gets its own copy of Count/)
    s.f()
    # CPython: 2 2
    print("callables", s.g(), a.n)
    b = Count()
    c = b
    s.f = c  # tpyc: warning(/copies Count into field/)
    s.f()
    d = Count()
    e = Count()
    s.g = d if flag else e  # tpyc: warning(/copies Count into field/)
    s.g()
    # CPython: 1 1 0
    print("alias and ternary", b.n, d.n, e.n)
    fs: dict[int32, Callable[[], int32]] = {}
    g = Count()
    h = g
    fs[0] = h  # tpyc: warning(/copies Count into container/)
    fs[0]()
    k = Count()
    t: tuple[Callable[[], int32], int32] = (k, 1)  # tpyc: warning(/copies Count into owned storage/)
    t[0]()
    # CPython: 1 1
    print("element", g.n, k.n)


def main() -> None:
    each_target(H(), P(1))
    new_value(H())
    with_local(H())
    one_owner(H(), P(1), P(1))
    other_targets(H(), H(), P(1))
    callables(Slots(), True)
