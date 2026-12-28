# Where CPython shares the object and TPy copies it, a generic class that
# stores no `T` copies as the class written out does: with the warning, and
# with its `__copy__` run. A view's copy is a view of the same elements.
from __future__ import annotations
from tpy import Own, Span, copy, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class W[T]:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Hook:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __copy__(self) -> Own[Hook]:
        print("hook copied", self.k)
        return Hook(self.k)


class Hooked[T]:
    h: Hook

    def __init__(self, k: int32) -> None:
        self.h = Hook(k)


def append() -> None:
    w = W[N](1)
    ws: list[W[N]] = []
    ws.append(w)  # tpyc: warning(/copies W\[N\] into owned storage/)
    ws[0].k = 2
    print("append", w.k, ws[0].k)


def repeat() -> None:
    w = W[N](1)
    ws = [w] * 2  # tpyc: warning(/each place gets its own copy of W\[N\]/)
    ws[0].k = 3
    print("repeat", w.k, ws[0].k, ws[1].k)


def take(w: Own[W[N]]) -> int32:  # tpyc: warning(/param 'w' is never consumed/)
    w.k = 9
    return w.k


def argument() -> None:
    w = W[N](1)
    n = take(w)  # tpyc: warning(/copies W\[N\] into owned storage/)
    print("argument", w.k, n)


def stored_tuple() -> None:
    w = W[N](1)
    ts: list[tuple[W[N], int32]] = []
    t = (w, 1)
    ts.append(t)  # tpyc: warning(/copies W\[N\] into owned storage \(tuple element 0\)/)
    ts[0][0].k = 4
    print("tuple", w.k, ts[0][0].k)


def fresh() -> Own[list[Hooked[N]]]:
    # Each fresh element of a list literal is copied into the list once.
    return [Hooked[N](5), Hooked[N](6)]


class Keeps:
    hs: list[Hooked[N]]

    def __init__(self) -> None:
        self.hs = [Hooked[N](11), Hooked[N](12)]


def literal() -> None:
    hs = fresh()
    print("literal", len(hs))
    ls = [Hooked[N](7), Hooked[N](8)]
    ls[0].h.k = 70
    print("local literal", len(ls), ls[0].h.k)
    ds = {1: Hooked[N](9), 2: Hooked[N](10)}
    print("dict literal", len(ds))
    k = Keeps()
    print("field literal", len(k.hs))


def total(s: Span[N]) -> int32:
    # Under CPython `copy()` gives new elements (BUGS.md#cpy-copy-of-view-copies-elements).
    t = copy(s)  # tpyc: ok
    t[0].k = 8
    return t[0].k + t[1].k


def view() -> None:
    xs = [N(1), N(2)]
    print("view", total(xs), xs[0].k)


def main() -> None:
    append()
    repeat()
    argument()
    stored_tuple()
    literal()
    view()


main()
