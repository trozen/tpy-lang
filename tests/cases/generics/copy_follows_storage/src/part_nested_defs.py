# An escaping nested def copies what a capture holds, as a lambda does: one
# held as a pointer needs no copy of its object, and a write through it reaches
# the object. The loop sections hold a step that only refers to its elements.
from __future__ import annotations
from typing import Callable
from tpy import Own, int32, readonly
from fixtures import N
from part_captures import Closes, M, Plain, StoresN


def optional(h: Closes | None) -> Callable[[], int32]:
    def bump() -> int32:  # tpyc: ok
        if h is not None:
            # Written through the capture.
            h.k += 1
            return h.k
        return 0
    return bump


def union(h: M | N) -> Callable[[], int32]:
    def read() -> int32:  # tpyc: ok
        return h.k if isinstance(h, N) else 0
    return read


def borrowed_tuple(h: Closes) -> None:
    t = (h, 1)
    def bump() -> int32:  # tpyc: ok
        t[0].k += 1
        return t[0].k
    f: Callable[[], int32] = bump
    f()
    print("def tuple", f(), h.k)


def nested_tuple(t: tuple[tuple[StoresN, int32], int32]) -> Callable[[], int32]:
    def read() -> int32:  # tpyc: ok
        return t[0][0].n.k
    return read


def nested_tuple_lambda(t: tuple[tuple[StoresN, int32], int32]) -> Callable[[], int32]:
    return lambda: t[0][0].n.k  # tpyc: ok


# The tuple owns its `Plain`, so that one is copied, and says so.
def owns_copyable(h: Closes) -> None:
    t = (h, Plain(2))
    def read() -> int32:  # tpyc: warning(/may keep its own copy of 't'/)
        return t[0].k + t[1].k
    f: Callable[[], int32] = read
    h.k = 40
    print("def owns copyable", f(), t[1].k)


# The readonly object it owns is copied; the one it borrows needs no copy.
def owns_readonly(t: tuple[N, Own[readonly[Plain]]]) -> Callable[[], int32]:
    def read() -> int32:  # tpyc: warning(/may keep its own copy of 't'/)
        return t[0].k + t[1].k
    return read


# `again` copies `tick`, and with it the `Plain` its tuple owns; the borrowed
# `Closes` beside it, which has no copy, does not hide that. Only one of the
# two copies is called, so CPython prints the same.
def sibling_mixed(t: tuple[Closes, Own[Plain]]) -> None:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    def tick() -> int32:  # tpyc: warning(/may keep its own copy of 't'/)
        t[1].k += 1
        return t[1].k
    def again() -> int32:  # tpyc: warning(/copies nested function 'tick', and with it what it may hold of 't'/)
        return tick()
    f: Callable[[], int32] = again
    f()
    print("def sibling mixed", f())
    if t[0].k < 0:
        print(tick())


# The tuple holds only a pointer: neither closure copies an object.
def sibling_borrowed(t: tuple[Closes, int32]) -> None:
    def tick() -> int32:  # tpyc: ok
        t[0].k += 1
        return t[0].k
    def again() -> int32:  # tpyc: ok
        return tick()
    f: Callable[[], int32] = again
    f()
    print("def sibling borrowed", tick(), f(), t[0].k)


# The string is copied, and says so, though the `Closes` beside it is not.
def string_beside(t: tuple[Closes, str]) -> None:
    def read() -> int32:  # tpyc: warning(/may keep its own copy of 't'/)
        return int32(len(t[1])) + t[0].k
    def again() -> int32:  # tpyc: warning(/copies nested function 'read', and with it what it may hold of 't'/)
        return read()
    f: Callable[[], int32] = again
    g: Callable[[], int32] = lambda: int32(len(t[1])) + t[0].k  # tpyc: warning(/may keep its own copy of 't'/)
    t[0].k = 50
    print("string beside", f(), read(), g())


# The step holds references, so the capture copies no object; the loop
# variable's record does not say so, which is what the copy check reads.
def loop_zip(xs: list[Closes], ns: list[int32]) -> None:
    for t in zip(xs, ns):
        f: Callable[[], int32] = lambda: t[1]  # tpyc: warning(/'t' is bound again on each iteration/) copy_gap(zip-tuple-lambda-capture-arrow, extra, TpyLambda.capture t at 0)
        def g() -> int32:  # tpyc: warning(/'t' is bound again on each iteration/) copy_gap(zip-tuple-lambda-capture-arrow, extra, TpyNestedDef.capture t at 0)
            return t[1]
        h: Callable[[], int32] = g
        print("loop zip", f(), h())


def loop_enumerate(xs: list[Closes]) -> None:
    for t in enumerate(xs):
        f: Callable[[], int32] = lambda: t[0]  # tpyc: warning(/'t' is bound again on each iteration/) copy_gap(zip-tuple-lambda-capture-arrow, extra, TpyLambda.capture t at 1)
        def g() -> int32:  # tpyc: warning(/'t' is bound again on each iteration/) copy_gap(zip-tuple-lambda-capture-arrow, extra, TpyNestedDef.capture t at 1)
            return t[0]
        h: Callable[[], int32] = g
        print("loop enumerate", f(), h())


# The step refers to the dict's value.
def loop_items(d: dict[int32, Closes]) -> None:
    for t in d.items():
        f: Callable[[], int32] = lambda: t[1].k  # tpyc: warning(/'t' is bound again on each iteration/)
        def g() -> int32:  # tpyc: warning(/'t' is bound again on each iteration/)
            return t[1].k
        h: Callable[[], int32] = g
        d[t[0]].k += 5
        print("loop items", f(), h())


def main() -> None:
    c = Closes(1)
    bump = optional(c)
    bump()
    print("def optional", bump(), c.k)
    n = N(1)
    u = union(n)
    n.k = 31
    print("def union", u())
    borrowed_tuple(c)
    w = StoresN(N(1))
    v = nested_tuple(((w, 1), 2))
    x = nested_tuple_lambda(((w, 1), 2))
    w.n.k = 32
    print("nested tuple", v(), x())
    owns_copyable(c)
    sibling_mixed((c, Plain(2)))
    sibling_borrowed((c, 1))
    string_beside((c, "ab"))
    r = owns_readonly((n, Plain(2)))
    n.k = 33
    print("def owns readonly", r())
    xs = [Closes(1), Closes(2)]
    loop_zip(xs, [7, 8])
    loop_enumerate(xs)
    d: dict[int32, Closes] = {}
    d[1] = Closes(3)
    loop_items(d)
