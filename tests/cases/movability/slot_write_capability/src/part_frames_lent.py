# Frame writes of a @nomove reference type that keep compiling because
# nothing moves: a lent value waits in an awaiting `finally` as a pointer, a
# generic `with` target is lent at a reference type, an awaited value read
# where the `await` is, an awaited tuple lending its record. Each value is
# mutated through its source after.
import asyncio
from typing import Iterator
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


async def lent_return(p: P) -> P:
    # A lent return waiting while the finally awaits: a pointer to `p`.
    try:
        return p
    finally:
        await asyncio.sleep(0)


async def lent_return_generic[T](p: T) -> T:
    # Its generic twin at a reference type.
    try:
        return p
    finally:
        await asyncio.sleep(0)


async def pending_return(p: P) -> int32:
    v = await lent_return(p)
    w = await lent_return_generic(p)
    p.n += 10
    return v.n + w.n


class BoxMgr[T]:
    def __init__(self, v: Own[T]) -> None:
        self.val = v

    def __enter__(self) -> T:
        return self.val

    def __exit__(self, et, ev, tb) -> None:
        pass


def with_lent[T](m: BoxMgr[T]) -> Iterator[int32]:
    # A generic `with` target in the frame: `__enter__()` lends a reference T.
    with m as v:
        yield 1


async def pair(p: P) -> tuple[P, int32]:
    await asyncio.sleep(0)
    return (p, 1)


async def pair_finally(p: P) -> tuple[P, int32]:
    # A tuple lending `p` waits for the awaiting finally: a pointer moves.
    try:
        return (p, 1)
    finally:
        await asyncio.sleep(0)


async def pair_finally_generic[T](p: T) -> tuple[T, int32]:
    # Its generic twin at a reference type: the lent element is a pointer.
    try:
        return (p, 1)
    finally:
        await asyncio.sleep(0)


async def await_tuple_generic(p: P) -> int32:
    w = await pair_finally_generic(p)
    w[0].n += 5
    return w[1]


async def await_tuple(p: P) -> int32:
    # An awaited tuple lending `p` binds a frame local: only pointers move.
    u = await pair(p)
    u[0].n += 3
    w = await pair_finally(p)
    w[0].n += 5
    return u[1] + w[1]


async def make(n: int32) -> Own[P]:
    return P(n)


async def awaited_temporary() -> int32:
    # The awaited value is read where the `await` is: no binding.
    return (await make(9)).n


def main() -> None:
    p = P(1)
    print("pending_return", asyncio.run(pending_return(p)), p.n)
    bm = BoxMgr[P](P(3))
    for x in with_lent(bm):
        bm.val.n += x
    print("with_lent", bm.val.n)
    print("awaited_temporary", asyncio.run(awaited_temporary()))
    q = P(4)
    print("await_tuple", asyncio.run(await_tuple(q)), q.n)
    g = P(4)
    print("await_tuple_generic", asyncio.run(await_tuple_generic(g)), g.n)
