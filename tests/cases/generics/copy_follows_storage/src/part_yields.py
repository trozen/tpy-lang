# A yielded tuple points at its objects, so one that cannot be copied is
# yielded too, whatever keeps it from being copied; a write in the loop
# reaches the caller's object.
from __future__ import annotations
from typing import Iterator
from tpy import int32, take_ptr
from fixtures import N, Points


class HoldsN:
    n: N
    k: int32

    def __init__(self, k: int32) -> None:
        self.n = N(k)
        self.k = k


class HoldsUnion:
    u: N | int32
    k: int32

    def __init__(self, k: int32) -> None:
        self.u = k
        self.k = k


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("close", self.k)


def generic(r: Points[N]) -> Iterator[tuple[Points[N], int32]]:  # tpyc: ok
    yield (r, 1)


def nocopy_object(n: N) -> Iterator[tuple[N, int32]]:  # tpyc: ok
    yield (n, 1)


def field(h: HoldsN) -> Iterator[tuple[HoldsN, int32]]:  # tpyc: ok
    yield (h, 1)


def union(h: HoldsUnion) -> Iterator[tuple[HoldsUnion, int32]]:  # tpyc: ok
    yield (h, 1)


def closes(c: Closes) -> Iterator[tuple[Closes, int32]]:  # tpyc: ok
    yield (c, 1)


def maybe_generic(r: Points[N]) -> Iterator[tuple[Points[N] | None, int32]]:  # tpyc: ok
    yield (r, 1)


def maybe_field(h: HoldsN) -> Iterator[tuple[HoldsN | None, int32]]:  # tpyc: ok
    yield (h, 1)


def main() -> None:
    n = N(1)
    r = Points[N](take_ptr(n), 1)
    for a, _ in generic(r):
        a.k = 91
    for b, _ in nocopy_object(n):
        b.k = 92
    h = HoldsN(1)
    for c, _ in field(h):
        c.k = 93
    u = HoldsUnion(1)
    for d, _ in union(u):
        d.k = 94
    x = Closes(1)
    for e, _ in closes(x):
        e.k = 95
    print("yield", r.k, n.k, h.k, u.k, x.k)
    for f, _ in maybe_generic(r):
        if f is not None:
            f.k = 96
    for g, _ in maybe_field(h):
        if g is not None:
            g.k = 97
    print("yield optional", r.k, h.k)
