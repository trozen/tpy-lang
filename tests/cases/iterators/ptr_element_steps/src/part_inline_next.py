# A result of an open type read inside a larger expression: the value lives
# until the call it is passed to returns. Heap strings, so a read of a dead
# slot shows in the output.
import asyncio
from typing import Iterator
from fixtures import Box, each, ptrs


def pick[T](a: T, b: T) -> T:
    return a


def first[T](it: Iterator[T], d: T) -> T:
    try:
        return pick(next(it), d)
    except StopIteration:
        return d


def returned[T](it: Iterator[T], d: T) -> T:
    try:
        return next(it)
    except StopIteration:
        return d


def between[T](it: Iterator[T], t: T) -> bool:
    try:
        # The middle operand is held across both comparisons.
        return t == next(it) == t
    except StopIteration:
        return False


async def gather[T](it: Iterator[T], out: list[T], d: T) -> None:
    await asyncio.sleep(0)
    try:
        out.append(pick(next(it), d))
    except StopIteration:
        out.append(d)


def main() -> None:
    a = Box(1)
    b = Box(2)
    ps = ptrs(a, b)
    p = first(each(ps), ps[1])
    if p is not None:
        p.n += 5
    print("inline ptr", a.n, b.n)
    print("inline int", first(each([7, 8]), 9))
    long = ["a string long enough to live on the heap", "another such string on the heap"]
    print("inline str", first(each(long), "none"))
    print("returned str", returned(each(long), "none"))
    print("chained", between(each(ps), ps[0]), between(each([7]), 7), between(each(long), long[0]))
    out: list[str] = []
    steps = each(long)
    asyncio.run(gather(steps, out, "none"))
    print("async str", out)
    bs = [Box(3), Box(4)]
    first(each(bs), b).n += 5
    print("inline class", bs[0].n)
