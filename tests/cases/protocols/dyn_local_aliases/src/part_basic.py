# Sources at each body position: function, method, constructor, @error_return
# body and closure.
from typing import Callable

from tpy import error_return, int32, readonly

from fixtures import Shape, Area, Sq, Pinned, Dog, V, VI, Bad, make_sq


# free function: a local and a parameter source are aliased
def free_function(q: Sq) -> None:
    s: Shape = q  # tpyc: ok
    s.grow()
    r = Sq(4)
    t: Shape = r  # tpyc: ok
    r.grow()
    print("free_function", s.area(), q.s, t.area())


# inferred-const parameter: `q` is only read, so it binds const; a write
# through `m` (the same object) shows through both protocol locals
def inferred_const(q: Sq, m: Sq) -> None:
    s: Area = q  # tpyc: ok
    t: Shape = q  # tpyc: ok
    m.s += 1
    print("inferred_const", s.area(), t.area())


# readonly parameter at a readonly-only and at a mixed protocol
def readonly_param(q: readonly[Sq], m: Sq) -> None:
    s: readonly[Area] = q  # tpyc: ok
    t: readonly[Shape] = q  # tpyc: ok
    m.s += 1
    print("readonly_param", s.area(), t.area())


# hoisted owned slot and narrowed optional sources
def pointer_sources(o: Sq | None) -> None:
    for _i in range(1):
        b = Sq(2)
    s: Shape = b  # tpyc: ok
    s.grow()
    print("pointer_sources", s.area(), b.s)
    if o is not None:
        t: Shape = o  # tpyc: ok
        t.grow()
        print("pointer_sources", t.area(), o.s)


# @nocopy source: aliased, so nothing is copied
def nocopy_source(n: Pinned) -> None:
    s: Shape = n  # tpyc: ok
    s.grow()
    print("nocopy_source", s.area(), n.s)


# inheritance conformer: the local is the object's address (mutable and
# const source), a reseat to a fresh Dog owns it, a reseat back aliases
def inheritance(d: Dog, c: Dog) -> None:
    s: Shape = d  # tpyc: ok
    s.grow()
    k: Shape = c  # tpyc: ok
    print("inheritance", s.area(), d.s, k.area())
    s = Dog(5)  # tpyc: ok
    s.grow()
    print("inheritance", s.area(), d.s)
    s = d  # tpyc: ok
    s.grow()
    print("inheritance", s.area(), d.s)


# value type: a name binding copies (the rebind of `v` is not seen through `s`)
def value_type() -> None:
    v = V(2)
    s: Area = v  # tpyc: ok
    w = VI(3)
    t: Area = w  # tpyc: ok
    v = V(5)
    w = VI(6)
    print("value_type", s.area(), v.s, t.area(), w.s)


# rvalue ctor / call: the local owns the fresh object
def rvalues(q: Sq) -> None:
    s: Shape = Sq(q.s)  # tpyc: ok
    s.grow()
    t: Shape = make_sq(7)  # tpyc: ok
    t.grow()
    print("rvalues", s.area(), q.s, t.area())


# protocol-typed source: aliased
def protocol_source(p: Shape) -> None:
    s: Shape = p  # tpyc: ok
    s.grow()
    print("protocol_source", s.area(), p.area())


# method and constructor bodies
class User:
    k: int32

    def __init__(self, q: Sq) -> None:
        s: Shape = q  # tpyc: ok
        s.grow()
        self.k = q.s
        print("constructor", s.area(), q.s)

    def method(self, q: Sq) -> None:
        s: Shape = q  # tpyc: ok
        s.grow()
        print("method", s.area(), q.s, self.k)


# @error_return body
@error_return(Bad)
def error_return_body(q: Sq) -> int32:
    s: Shape = q  # tpyc: ok
    s.grow()
    if q.s < 0:
        raise Bad
    print("error_return_body", s.area(), q.s)
    return q.s


# closure reading the local: it sees the object, not a copy; the capture copies
# the local's pointer, so the hedged warning is spurious
# (BUGS.md#hedged-capture-copy-unrebound-param)
def closure(q: Sq) -> None:
    s: Shape = q
    f: Callable[[], int32] = lambda: s.area()  # tpyc: warning(/may keep its own copy of 's'/)
    q.grow()
    print("closure", f(), q.s)


def main() -> None:
    free_function(Sq(2))
    x = Sq(2)
    inferred_const(x, x)
    y = Sq(3)
    readonly_param(y, y)
    pointer_sources(Sq(3))
    nocopy_source(Pinned(2))
    inheritance(Dog(2), Dog(4))
    value_type()
    rvalues(Sq(2))
    protocol_source(Sq(4))
    u = User(Sq(2))
    u.method(Sq(3))
    try:
        error_return_body(Sq(2))
    except Bad:
        print("error_return_body raised")
    closure(Sq(2))
