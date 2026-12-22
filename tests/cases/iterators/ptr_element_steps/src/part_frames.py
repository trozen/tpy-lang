# Generator and coroutine frames whose loop variable is a Ptr element of an
# open `Iterable[T]`, and the itertools functions written that way.
import asyncio
import itertools
from typing import Iterable, Iterator
from tpy import Ptr
from fixtures import Box, bump, ptrs, put


def twice[T](xs: Iterable[T]) -> Iterator[T]:
    for x in xs:
        yield x
        yield x


async def walk[T](xs: Iterable[T], out: list[T]) -> None:
    for x in xs:
        # The loop variable lives in the frame across the suspension.
        await asyncio.sleep(0)
        out.append(x)


def small(p: Ptr[Box]) -> bool:
    return p is not None and p.n < 40


def main() -> None:
    a = Box(1)
    b = Box(2)
    ps = ptrs(a, b)
    for p in twice(ps):
        bump(p)
    print("twice", a.n, b.n)
    for p in itertools.islice(ps, 1):
        bump(p)
    print("islice", a.n, b.n)
    for p in itertools.takewhile(small, ps):
        bump(p)
    print("takewhile", a.n, b.n)
    for p in itertools.dropwhile(small, ps):
        bump(p)
    print("dropwhile", a.n, b.n)
    seen: list[Ptr[Box]] = []
    asyncio.run(walk(ps, seen))
    for p in seen:
        bump(p)
    print("async", a.n, b.n)
    # The frame keeps the pointer it stepped to when the element is replaced
    # between its two yields.
    pb: Ptr[Box] = b
    one: list[Ptr[Box]] = []
    pa: Ptr[Box] = a
    one.append(pa)
    for p in twice(one):
        bump(p)
        put(one, 0, pb)
    print("replaced", a.n, b.n)
