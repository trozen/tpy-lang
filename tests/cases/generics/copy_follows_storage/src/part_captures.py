# An escaping lambda copies what a capture holds. One held as a pointer -- a
# `T | None` or union parameter, the borrowed element of a tuple -- copies the
# pointer, so its object needs no copy, and a write after the lambda exists
# reaches it.
from __future__ import annotations
from typing import Callable
from tpy import Own, int32, nocopy
from fixtures import N


@nocopy
class M:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        pass


class ClosesToo:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        pass


class Plain:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Stores[T]:
    n: T

    def __init__(self, n: Own[T]) -> None:
        self.n = n


class StoresN:
    n: N

    def __init__(self, n: Own[N]) -> None:
        self.n = n


def call(f: Callable[[], int32]) -> int32:
    return f()


def optional_generic(h: Stores[N] | None) -> Callable[[], int32]:
    return lambda: h.n.k if h is not None else 0  # tpyc: ok


def optional_written(h: StoresN | None) -> Callable[[], int32]:
    return lambda: h.n.k if h is not None else 0  # tpyc: ok


def optional_del(h: Closes | None) -> Callable[[], int32]:
    return lambda: h.k if h is not None else 0  # tpyc: ok


def optional_argument(h: Closes | None) -> int32:
    return call(lambda: h.k if h is not None else 0)  # tpyc: ok


def union_nocopy(h: M | N) -> Callable[[], int32]:
    return lambda: h.k if isinstance(h, N) else 0  # tpyc: ok


def union_del(h: Closes | ClosesToo) -> Callable[[], int32]:
    return lambda: h.k if isinstance(h, Closes) else 0  # tpyc: ok


def tuple_returned(h: StoresN) -> Callable[[], int32]:
    t = (h, 1)
    return lambda: t[0].n.k  # tpyc: ok


def tuple_generic(h: Stores[N]) -> None:
    t = (h, 1)
    f: Callable[[], int32] = lambda: t[0].n.k  # tpyc: ok
    h.n.k = 26
    print("tuple generic", f())


def tuple_written(h: StoresN) -> None:
    t = (h, 1)
    f: Callable[[], int32] = lambda: t[0].n.k  # tpyc: ok
    h.n.k = 27
    print("tuple written", f())


def tuple_of_optional(h: Closes | None) -> None:
    t = (h, 1)
    f: Callable[[], int32] = lambda: t[1] if t[0] is not None else 0  # tpyc: ok
    print("tuple of optional", f())


# The tuple owns its fresh `Plain`, so that one is copied, and says so.
def tuple_owns_copyable(h: StoresN) -> None:
    t = (h, Plain(2))
    f: Callable[[], int32] = lambda: t[0].n.k + t[1].k  # tpyc: warning(/may keep its own copy of 't'/)
    h.n.k = 28
    print("tuple owns copyable", f())


def main() -> None:
    g = Stores(N(1))
    w = StoresN(N(1))
    c = Closes(1)
    n = N(1)
    a = optional_generic(g)
    b = optional_written(w)
    d = optional_del(c)
    e = union_nocopy(n)
    u = union_del(c)
    v = tuple_returned(w)
    g.n.k = 21
    w.n.k = 22
    c.k = 23
    n.k = 24
    print("optional", a(), b(), d(), optional_argument(c))
    print("union", e(), u())
    print("tuple returned", v())
    tuple_generic(g)
    tuple_written(w)
    tuple_owns_copyable(w)
    tuple_of_optional(c)
