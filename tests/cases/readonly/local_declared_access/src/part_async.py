# A declared readonly local bound by a walrus, an unpack, mixed arms and a
# with target in an async frame, and by a with target in a generator frame;
# an owned readonly frame local's readonly method variants and last-use move.
import asyncio
from typing import Iterator

from tpy import int32, readonly

from fixtures import A, Pair, find, take
from part_binders import Mgr


async def co_walrus(ro: readonly[A], m: A, owner: A) -> int32:
    # async walrus: a readonly value rebinds the declared frame local
    # (`owner` is the object `ro` lends).
    p: readonly[A] | None = m
    k = (p := ro).n  # tpyc: ok
    await asyncio.sleep(0)
    owner.n += 10
    return k * 100 + (p.n if p is not None else -1)


async def co_unpack(ro: readonly[A], m: A, owner: A) -> int32:
    # async unpack: a readonly element into the declared frame local.
    p: readonly[A] | None = m
    await asyncio.sleep(0)
    p, k = ro, 1  # tpyc: ok
    owner.n += 10
    return k * 100 + (p.n if p is not None else -1)


async def co_mixed(ro: readonly[A], xs: list[A], c: bool) -> int32:
    # async mixed arms: a readonly and a mutable Optional source.
    s: readonly[A] | None = None
    if c:
        s = ro  # tpyc: ok
    else:
        s = find(xs)  # tpyc: ok
    await asyncio.sleep(0)
    xs[0].n += 1
    return s.n if s is not None else -1


async def co_with(ro: readonly[A]) -> int32:
    # async with-as: `__enter__` lends readonly into the declared local.
    p: readonly[A] = ro
    mgr = Mgr(8)
    with mgr as p:  # tpyc: ok
        await asyncio.sleep(0)
        mgr.a.n += 1
        return p.n


async def co_pins(k: int32) -> int32:
    # async: an owned readonly frame slot runs the readonly variants (the
    # call is the slot's last read:
    # BUGS.md#owned-readonly-name-reread-call-refused).
    p: readonly[Pair] = Pair()
    await asyncio.sleep(0)
    return p.m(k)  # tpyc: ok


async def co_pins_sub(k: int32) -> int32:
    p: readonly[Pair] = Pair()
    await asyncio.sleep(0)
    return p[k]  # tpyc: ok


async def co_move() -> int32:
    # async: the owned readonly Optional copies into the owning sink at its
    # last use, after a suspension (it never gives its object away).
    s: readonly[A] | None = A(6)
    await asyncio.sleep(0)
    if s is not None:
        return take(s)  # tpyc: warning(/copies A into owned storage/)
    return -1


def gen_with(ro: readonly[A]) -> Iterator[int32]:
    # generator with-as: the same across a yield.
    p: readonly[A] = ro
    mgr = Mgr(8)
    with mgr as p:  # tpyc: ok
        yield 0
        mgr.a.n += 1
        yield p.n


async def amain() -> None:
    ro = A(1)
    m = A(2)
    print("async_walrus", await co_walrus(ro, m, ro))
    print("async_unpack", await co_unpack(ro, m, ro))
    xs = [A(3)]
    print("async_mixed", await co_mixed(ro, xs, True),
          await co_mixed(ro, xs, False))
    print("async_with", await co_with(ro))
    print("async_pins", await co_pins(1), await co_pins_sub(1))
    print("async_move", await co_move())


def main() -> None:
    asyncio.run(amain())
    print("gen_with", list(gen_with(A(1))))
