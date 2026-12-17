# A declared readonly local in a generator and an async frame under every
# binder, and a generic beside its concrete twin.
import asyncio
from typing import Iterator

from tpy import int32, readonly

from fixtures import A, Pair, find, take


def gen(ro: readonly[A], xs: list[A], c: bool) -> Iterator[int32]:
    # generator: mixed sources into one frame field, across a yield.
    s: readonly[A] | None = None
    if c:
        s = ro  # tpyc: ok
    else:
        s = find(xs)  # tpyc: ok
    yield 0
    xs[0].n += 1
    yield s.n if s is not None else -1


def gen_noinit(ro: readonly[A], m: A, c: bool) -> Iterator[int32]:
    # generator: an annotation-only declaration.
    s: readonly[A] | None  # tpyc: ok
    if c:
        s = ro
    else:
        s = m
    yield 0
    m.n += 1
    yield s.n if s is not None else -1


def gen_bare(m: A) -> Iterator[int32]:
    # generator: an annotation-only declaration bound only a mutable value
    # after a yield; the frame field is const by the declaration.
    p: readonly[A] | None  # tpyc: ok
    yield 0
    p = m
    m.n += 1
    yield p.n if p is not None else -1


def gen_fresh(ro: readonly[A], c: bool) -> Iterator[int32]:
    # generator: a fresh value into a declared readonly Optional, kept across
    # a yield, then rebound from a readonly source.
    s: readonly[A] | None = A(4)  # tpyc: ok
    yield s.n if s is not None else -1
    if c:
        s = ro  # tpyc: ok
    yield s.n if s is not None else -1


def gen_take() -> Iterator[int32]:
    # generator: the frame's owned readonly Optional copies out at its last
    # use.
    s: readonly[A] | None = A(6)
    yield 1
    if s is not None:
        yield take(s)  # tpyc: warning(/copies A into owned storage/)


def gen_pins(k: int32) -> Iterator[int32]:
    # generator: an owned readonly frame slot runs the readonly variants
    # (the call is the slot's last read:
    # BUGS.md#owned-readonly-name-reread-call-refused).
    p: readonly[Pair] = Pair()
    yield 0
    yield p[k]  # tpyc: ok
    yield p.m(k)  # tpyc: ok


def gen_walrus(ro: readonly[A], m: A, owner: A) -> Iterator[int32]:
    # generator: a walrus rebinds the declared frame local (`owner` is the
    # object `ro` lends).
    p: readonly[A] | None = m
    yield (p := ro).n  # tpyc: ok
    owner.n += 10
    yield p.n if p is not None else -1


def gen_unpack(ro: readonly[A], m: A, owner: A) -> Iterator[int32]:
    # generator: an unpack after a yield.
    p: readonly[A] | None = m
    yield 0
    p, k = ro, 1  # tpyc: ok
    owner.n += 10
    yield k
    yield p.n if p is not None else -1


def gen_for_unpack(ts: list[tuple[A, int32]],
                   rts: readonly[list[tuple[A, int32]]]) -> Iterator[int32]:
    # generator: a for-unpack head over a readonly list (`rts` is `ts` lent
    # readonly).
    p: readonly[A] | None = None
    for p, k in rts:  # tpyc: ok
        yield k
    ts[0][0].n += 1
    yield p.n if p is not None else -1


def gen_for_unpack_mut(ts: list[tuple[A, int32]],
                       ro: readonly[A]) -> Iterator[int32]:
    # generator: a for-unpack head over a mutable list into the declared
    # local, then a readonly rebind: the frame field is const by the
    # declaration, whatever binder writes it.
    p: readonly[A] | None = None
    for p, k in ts:  # tpyc: ok
        yield k
    ts[0][0].n += 1
    yield p.n if p is not None else -1
    p = ro  # tpyc: ok
    yield p.n


async def co_for_unpack_mut(ts: list[tuple[A, int32]],
                            ro: readonly[A]) -> int32:
    # async: the same across an await.
    p: readonly[A] | None = None
    for p, k in ts:  # tpyc: ok
        await asyncio.sleep(0)
    ts[0][0].n += 1
    n = p.n if p is not None else -1
    p = ro  # tpyc: ok
    return n * 100 + p.n


async def coro(ro: readonly[A], m: A, c: bool) -> int32:
    # async: a plain readonly local across an await.
    s: readonly[A] = m  # tpyc: ok
    if c:
        s = ro
    await asyncio.sleep(0)
    m.n += 1
    return s.n


def pick[T](x: T, y: readonly[T], c: bool) -> readonly[T]:
    # generic: as its concrete twin below.
    p: readonly[T] = x  # tpyc: ok
    if c:
        p = y
    return p


def pick_a(x: A, y: readonly[A], c: bool) -> readonly[A]:
    p: readonly[A] = x  # tpyc: ok
    if c:
        p = y
    return p


async def amain(ro: A, m: A) -> None:
    print("async", await coro(ro, m, False), await coro(ro, m, True))
    print("async_for_unpack", await co_for_unpack_mut([(A(5), 10)], ro))


def main() -> None:
    ro = A(1)
    m = A(2)
    xs = [A(3)]
    print("gen", list(gen(ro, xs, False)), list(gen(ro, xs, True)))
    print("gen_noinit", list(gen_noinit(ro, m, False)))
    print("gen_bare", list(gen_bare(m)))
    print("gen_fresh", list(gen_fresh(ro, False)), list(gen_fresh(ro, True)))
    print("gen_take", list(gen_take()))
    print("gen_pins", list(gen_pins(1)))
    print("gen_binders", list(gen_walrus(ro, m, ro)),
          list(gen_unpack(ro, m, ro)))
    ro.n = 1
    ts = [(A(5), 10)]
    print("gen_for_unpack", list(gen_for_unpack(ts, ts)))
    print("gen_for_unpack_mut", list(gen_for_unpack_mut([(A(5), 10)], ro)))
    asyncio.run(amain(ro, m))
    # the picked local aliases its source: a later write shows through it.
    g = pick(m, ro, False)
    ga = pick_a(m, ro, False)
    m.n += 1
    print("generic", g.n, ga.n)
    g = pick(m, ro, True)
    ga = pick_a(m, ro, True)
    ro.n += 1
    print("generic", g.n, ga.n)
