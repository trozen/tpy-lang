# `t = (h, 1)` over an object that cannot be copied, in every kind of body: the
# tuple points at the object, so a write through it reaches the object.
from __future__ import annotations
import asyncio
from typing import Iterator
from tpy import int32
from fixtures import N


class Holder:
    n: N
    seen: int32

    # A constructor body.
    def __init__(self, k: int32, other: N) -> None:
        self.n = N(k)
        t = (other, 1)  # tpyc: ok
        t[0].k += 10
        self.seen = other.k

    def method(self) -> int32:
        t = (self.n, 1)  # tpyc: ok
        t[0].k += 10
        return self.n.k


# The tuple is held across the suspension.
def generator(n: N) -> Iterator[int32]:
    t = (n, 1)  # tpyc: ok
    t[0].k += 10
    yield t[1]
    t[0].k += 10
    yield t[0].k


async def coroutine(n: N) -> int32:
    t = (n, 1)  # tpyc: ok
    t[0].k += 10
    await asyncio.sleep(0)
    t[0].k += 10
    return t[0].k


class Scope:
    def __enter__(self) -> int32:
        return 5

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def with_body(n: N) -> None:
    with Scope() as k:
        t = (n, k)  # tpyc: ok
        t[0].k += t[1]
    print("with", n.k, t[0].k)


def try_finally(n: N) -> None:
    try:
        t = (n, 1)  # tpyc: ok
        t[0].k += 10
    finally:
        u = (n, 2)  # tpyc: ok
        u[0].k += 10
    print("try", n.k, u[0].k)


def main() -> None:
    n = N(1)
    h = Holder(2, n)
    print("ctor", h.seen, n.k)
    print("method", h.method(), h.n.k)
    for v in generator(n):
        n.k += 100
        print("generator", v, n.k)
    print("async", asyncio.run(coroutine(n)), n.k)
    with_body(n)
    try_finally(n)
