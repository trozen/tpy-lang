# Binding forms beside a declaration: unpack targets (literal, rebound, owned,
# repeated), the receiver (`o = self`) and a walrus.
import asyncio
from typing import Iterator

from tpy import int32, readonly, Own

from fixtures import H, P


# tuple-literal unpack: both names alias their sources
def unpack_gen(h: H, d: P) -> Iterator[int32]:
    a, b = h.pp, d  # tpyc: ok
    yield 0
    a.n += 10
    b.n += 20
    yield h.a.n + d.n


async def unpack_co(h: H, d: P) -> int32:
    a, b = h.pp, d  # tpyc: ok
    await asyncio.sleep(0)
    a.n += 10
    b.n += 20
    return h.a.n + d.n


# unpack target rebound after a suspension: every source of `a` is mutable,
# so the frame slot is a mutable pointer and each write reaches its source
def unpack_rebind_gen(t: tuple[P, P], d: P) -> Iterator[int32]:
    a, b = t
    a.n += 1
    yield a.n
    a = d  # tpyc: ok
    a.n += 100
    yield a.n + b.n


async def unpack_rebind_co(t: tuple[P, P], d: P) -> int32:
    a, b = t
    a.n += 1
    await asyncio.sleep(0)
    a = d  # tpyc: ok
    a.n += 100
    return a.n


# every source readonly (a readonly tuple's element, a readonly parameter):
# one const pointer slot, read only
def unpack_ro_gen(t: readonly[tuple[P, P]], r: readonly[P]) -> Iterator[int32]:
    a, b = t
    yield a.n
    a = r  # tpyc: ok
    yield a.n + b.n


# an `Own` element of a readonly tuple is the target's own object, written
# and rebound to a fresh one across a suspension; `b` aliases the caller's `d`
def pack(p: P) -> readonly[tuple[Own[P], P]]:
    return (P(10), p)


def unpack_own_gen(d: P) -> Iterator[int32]:
    a, b = pack(d)  # tpyc: ok
    a.n += 1
    yield a.n
    a = P(9)  # tpyc: ok
    a.n += 1
    yield a.n + b.n


async def unpack_own_co(d: P) -> int32:
    a, b = pack(d)  # tpyc: ok
    a.n += 1
    await asyncio.sleep(0)
    a = P(9)  # tpyc: ok
    a.n += 1
    return a.n + b.n


def unpack_own_sync(d: P) -> int32:
    a, b = pack(d)  # tpyc: ok
    a.n += 1
    a = P(a.n)  # tpyc: ok
    a.n += 1
    return a.n + b.n


# a tuple literal's targets each take their own element's const: `b` aliases
# the mutable `d` beside the readonly `r`
def unpack_lit_mixed_gen(r: readonly[P], d: P) -> Iterator[int32]:
    a, b = r, d  # tpyc: ok
    yield a.n
    b.n += 1
    yield d.n


# a repeated target binds the last element, as in CPython
def unpack_repeat_gen(t: tuple[P, P]) -> Iterator[int32]:
    a, a = t  # tpyc: ok
    yield 0
    a.n += 1
    yield a.n


class C:
    n: int32

    def __init__(self) -> None:
        self.n = 1

    # receiver: the local aliases the object the method runs on
    def walk(self) -> Iterator[int32]:
        o = self  # tpyc: ok
        yield o.n
        o.n += 1
        yield self.n

    @readonly
    def peek(self) -> Iterator[int32]:
        o = self  # tpyc: ok
        yield o.n
        yield o.n

    async def bump(self) -> int32:
        o = self  # tpyc: ok
        await asyncio.sleep(0)
        o.n += 3
        return self.n


# walrus: the bound name aliases the element
def walrus_gen(h: H) -> Iterator[int32]:
    if (w := h.xs[1]).n > 0:  # tpyc: ok
        yield w.n
        w.n += 7
    yield h.xs[1].n


async def walrus_co(h: H) -> int32:
    k = (w := h.pp).n  # tpyc: ok
    await asyncio.sleep(0)
    w.n += k
    return h.a.n


def main() -> None:
    h = H()
    d = P(5)
    for n in unpack_gen(h, d):
        print("unpack gen:", n)
    h2 = H()
    d2 = P(5)
    print("unpack co:", asyncio.run(unpack_co(h2, d2)), h2.a.n, d2.n)
    t = (P(1), P(2))
    d3 = P(3)
    for n in unpack_rebind_gen(t, d3):
        print("unpack rebind gen:", n)
    print("unpack rebind gen after:", t[0].n, d3.n)
    print("unpack rebind co:", asyncio.run(unpack_rebind_co(t, d3)), t[0].n,
          d3.n)
    print("unpack ro gen:", [n for n in unpack_ro_gen(t, d3)])
    d5 = P(2)
    for n in unpack_own_gen(d5):
        print("unpack own gen:", n)
        d5.n += 100  # seen through `b`
    print("unpack own co:", asyncio.run(unpack_own_co(P(2))))
    print("unpack own sync:", unpack_own_sync(P(2)))
    d6 = P(4)
    print("unpack lit mixed gen:", [n for n in unpack_lit_mixed_gen(P(1), d6)],
          d6.n)
    t2 = (P(1), P(2))
    print("unpack repeat gen:", [n for n in unpack_repeat_gen(t2)], t2[0].n,
          t2[1].n)
    c = C()
    for n in c.walk():
        print("self gen:", n)
    for n in c.peek():
        print("self ro gen:", n)
        c.n += 10  # written through the caller's alias between resumes
    print("self co:", asyncio.run(c.bump()), c.n)
    h3 = H()
    for n in walrus_gen(h3):
        print("walrus gen:", n)
    h4 = H()
    print("walrus co:", asyncio.run(walrus_co(h4)))
