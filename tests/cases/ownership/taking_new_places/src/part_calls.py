# An argument handed to a TypedDict, a `Callable`, a `cast` or a bounded type
# parameter: silent where its object is new, given away or copied by the
# program, which then shares nothing.
from typing import Any, Callable, Iterable, cast
import tpy
from tpy import Own, ValueType, copy, int32, nocopy

from fixtures import Count, D, P, W, fields, one, show, take, twice


def grab[I: Iterable[Own[P]]](ps: I) -> int32:
    t = 0
    for p in ps:
        p.v += 10
        t += p.v
    return t


def total[I: Iterable[Own[int32]]](ns: I) -> int32:
    t = 0
    for n in ns:
        t += n
    return t


def make() -> Own[list[P]]:
    return [P(4)]


def typed_dict() -> None:
    p = P(1)
    d = D(p=copy(p), n=1)  # tpyc: ok
    p.v = 9
    e = D(p=p, n=2)  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyCall.param 0)
    f = D(p=P(3), n=3)  # tpyc: ok
    w = W(5)
    g = D(p=w.a, n=4)  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyCall.param 0)
    print("typed dict", d["p"].v, e["p"].v, f["p"].v, g["p"].v)


def keywords(o: Own[P]) -> None:
    p = P(1)
    q = copy(p)
    print("keywords", fields(p=q, n=1), p.v)  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyCall.param 0)
    print("keywords", fields(p=P(2), n=1), fields(p=o, n=1))  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyCall.param 0)


def callables() -> None:
    c = Count()
    d = copy(c)
    # A class object, a function and a lambda.
    print("callable", twice(d), c.n, twice(one), twice(lambda: 3))  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyCall.param 0)
    f: Callable[[], int32] = c  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyVarDecl.init)
    f()
    print("callable", f())


def casts() -> None:
    a: Any = P(1)
    q = cast(P, a)  # tpyc: ok copy_gap(any-cast-extracts-copy-silently, extra, TpyCall.param 1)
    q.v += 1
    b: Any = P(5)
    r = copy(cast(P, b))
    r.v = 9
    s = tpy.copy(cast(P, b))  # tpyc: ok
    s.v = 9
    n: Any = "s"
    print("cast", q.v, r.v, show(b), cast(str, n), show(n))  # tpyc: ok


def bounds() -> None:
    ps = [P(1)]
    print("bound", grab(copy(ps)), ps[0].v)  # tpyc: ok
    print("bound", grab(ps), grab(make()), grab([P(2)]))  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyCall.param 0)
    ns = [1, 2]
    print("bound", total(ns), len(ns))  # tpyc: ok


@nocopy
class N:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


# Asks the whole list, takes no element.
def some[I: Iterable[Own[N]]](ns: I) -> int32:
    return 1 if ns else 0


def nocopy_bound() -> None:
    ns = [N(1)]
    print("nocopy bound", some(ns), len(ns))  # tpyc: ok


def elements() -> None:
    ts = [(1, P(1))]
    xs = [copy(t[1]) for t in ts]  # tpyc: ok
    xs[0].v = 9
    ns = {t[0]: t[0] for t in ts}  # tpyc: ok
    print("element", ts[0][1].v, ns[1])


def box_own[T](x: Own[T]) -> Any:
    return x  # tpyc: ok


def box_copy[T](x: T) -> Any:
    return copy(x)  # tpyc: ok


def box_value[T: ValueType](x: T) -> Any:
    return x  # tpyc: ok


def boxes() -> None:
    p = P(1)
    a = box_copy(p)
    p.v = 5
    print("box", show(a), show(box_own(p)), show(box_value(3)))


def main() -> None:
    typed_dict()
    keywords(P(6))
    callables()
    casts()
    bounds()
    nocopy_bound()
    elements()
    boxes()
