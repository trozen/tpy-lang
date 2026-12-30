# The same store in the other statement positions.
from typing import Callable
from tpy import Own, int32, readonly
from fixtures import Box, Holder


class Guard:
    def __enter__(self) -> int32:
        return 0

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def closure(h: Holder, x: readonly[Box]) -> None:
    def put() -> None:
        h.b = x  # tpyc: warning(/copies Box into field/)

    put()
    h.b.n = 50


def in_finally(h: Holder, x: readonly[Box]) -> None:
    try:
        h.b.n = 0
    finally:
        h.b = x  # tpyc: warning(/copies Box into field/)
    h.b.n = 51


def in_with(h: Holder, x: readonly[Box]) -> None:
    with Guard():
        h.b = x  # tpyc: warning(/copies Box into field/)
    h.b.n = 52


def in_match(h: Holder, x: readonly[Box] | None) -> None:
    match x:
        case Box() as y:
            h.b = y  # tpyc: warning(/copies Box into field/)
            h.b.n = 53
        case None:
            pass


class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> int32:
        self.n += 1
        return self.n


class Caller:
    f: Callable[[], int32]

    def __init__(self, f: Counter) -> None:
        self.f = f


def owned_readonly(h: Holder, x: Own[readonly[Box]]) -> None:
    # An owned readonly object is never given away: a copy, last use or not.
    h.b = x  # tpyc: warning(/copies Box into field/)
    h.b.n = 54


def callable_field(c: Caller, k: readonly[Counter]) -> None:
    # The callable object is copied with its state, writing `__call__` or not.
    c.f = k  # tpyc: warning(/copies Counter into field/)


def main() -> None:
    b = Box(1)
    h = Holder(0)
    closure(h, b)
    print("closure", h.b.n, b.n)
    in_finally(h, b)
    print("finally", h.b.n, b.n)
    in_with(h, b)
    print("with", h.b.n, b.n)
    in_match(h, b)
    print("match", h.b.n, b.n)
    owned_readonly(h, Box(3))
    print("owned readonly", h.b.n)
    k = Counter()
    c = Caller(k)
    callable_field(c, k)
    print("callable", c.f(), c.f(), k.n)
