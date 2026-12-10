# The pointer-receiver member reads at the other positions: method,
# constructor, generator, async body and closure.
from __future__ import annotations
import asyncio
from typing import Iterator
from tpy import int32
from fixtures import H, W, Repo, ptr, on


class Holder:
    k: int32

    def __init__(self) -> None:
        self.k = 20

    def bump(self, h: H, g: H, c: bool) -> None:
        # Method: a select of pointers.
        o = (ptr(h) if c else ptr(g)).o  # tpyc: ok
        if o is not None:
            o.n += self.k


class Result:
    v: int32

    def __init__(self, h: H) -> None:
        self.v = -1
        # Constructor: a `Ptr` field of a wrapper local.
        w = W(h)
        o = w.pp.o  # tpyc: ok
        if o is not None:
            o.n += 10
            self.v = o.n


def gen_wrapper(h: H) -> Iterator[int32]:
    # Generator: the alias survives a suspension.
    w = W(h)
    o = w.pp.o  # tpyc: ok
    yield 1
    if o is not None:
        o.n += 1
    yield 2


def gen_select(g: H, h: H, c: bool) -> Iterator[int32]:
    o = (ptr(g) if c else ptr(h)).o  # tpyc: ok
    yield 1
    if o is not None:
        o.n += 10
    yield 2


async def async_plain(h: H) -> int32:
    # Async body: the alias survives an await.
    o = ptr(h).o  # tpyc: ok
    await asyncio.sleep(0)
    if o is not None:
        o.n += 300
        return o.n
    return -1


def closure_find(r: Repo, c: bool) -> None:
    def inner() -> None:
        # Closure: an Optional-pointer select off a captured lender.
        o = (r.find(1) if c else r.find(2)).o  # tpyc: warning(/None access/)
        if o is not None:
            o.n += 50
    inner()
    print("closure find_select", on(r.h1), on(r.h2))


def main() -> None:
    h = H(1)
    g = H(2)
    Holder().bump(h, g, True)
    print("method select", on(h), on(g))
    res = Result(h)
    print("ctor wrapper", res.v, on(h))
    for _ in gen_wrapper(h):
        pass
    for _ in gen_select(g, h, True):
        pass
    print("gen", on(h), on(g))
    print("async plain", asyncio.run(async_plain(h)), on(h))
    closure_find(Repo(), False)
