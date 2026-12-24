# A class with both `__iter__` and `__next__`: every loop calls `__iter__` and
# steps what it returns; its own `__next__` is never what a loop over it runs.
import asyncio
from typing import Iterator
from tpy import int32, Own
import part_dispatch
import part_owned
import part_positions
import part_views


class P:
    v: int32

    def __init__(self, v: int32):
        self.v = v


class Bag:
    items: list[P]

    def __init__(self):
        self.items = [P(1), P(2)]

    def __iter__(self) -> Iterator[P]:
        for p in self.items:
            yield p

    def __next__(self) -> P:  # tpyc: warning(/no 'raise StopIteration'/)
        return self.items[0]


class Words:
    def __iter__(self) -> Iterator[str]:
        yield "seven"
        yield "eight"

    # Of another type than what a loop yields.
    def __next__(self) -> int32:  # tpyc: warning(/no 'raise StopIteration'/)
        return 99


class Count:
    n: int32
    stop: int32

    def __init__(self, stop: int32):
        self.n = 0
        self.stop = stop

    # A fresh object of the class itself.
    def __iter__(self) -> Own["Count"]:
        return Count(self.stop + 1)

    def __next__(self) -> int32:
        if self.n >= self.stop:
            raise StopIteration
        self.n += 1
        return self.n


class Pair[T]:
    a: T
    b: T

    def __init__(self, a: T, b: T):
        self.a = a  # tpyc: warning(/may copy T into field/)
        self.b = b  # tpyc: warning(/may copy T into field/)

    def __iter__(self) -> Iterator[T]:
        yield self.a
        yield self.b

    def __next__(self) -> T:  # tpyc: warning(/no 'raise StopIteration'/)
        return self.b


class Down:
    n: int32

    def __init__(self, n: int32):
        self.n = n

    def __iter__(self) -> "Down":
        return self

    def __next__(self) -> int32:
        if self.n == 0:
            raise StopIteration
        self.n -= 1
        return self.n


def bag_gen(b: Bag) -> Iterator[P]:
    for p in b:
        p.v += 1
        yield p


def words_gen(w: Words) -> Iterator[str]:
    for s in w:
        yield s


def count_gen(c: Count) -> Iterator[int32]:
    for n in c:
        yield n


def maybe_gen(c: Count | None) -> Iterator[int32]:
    if c is not None:
        for n in c:
            yield n


def pair_gen(p: Pair[int32]) -> Iterator[int32]:
    for n in p:
        yield n


def down_gen(d: Down) -> Iterator[int32]:
    for n in d:
        yield n


# The frame suspends inside the loop.
async def total(c: Count, w: Words) -> str:
    t = 0
    for n in c:
        await asyncio.sleep(0)
        t += n
    text = str(t)
    for s in w:
        await asyncio.sleep(0)
        text += s
    return text


async def twice(n: int32) -> int32:
    await asyncio.sleep(0)
    return n * 2


# An `await` inside an expression of a nested statement: the frame rebuilds
# every statement around it, the loops included.
async def nested(c: Count, w: Words) -> str:
    text = ""
    for n in c:
        if n > 1:
            text += str(1 + await twice(n))
    if text != "":
        for n in c:
            text += str(100 + await twice(n))
    try:
        for s in w:
            for n in c:
                text += s + str(10 + await twice(n))
    finally:
        text += "."
    return text


# Nested loops over a self-iterator and a class with both methods.
async def crossed(w: Words) -> int32:
    t = 0
    for a in Down(3):
        for s in w:
            if s == "eight":
                t = t + await twice(a) * await twice(len(s))
    return t


def main() -> None:
    b = Bag()
    # A write through the loop variable reaches the bag's own objects.
    for p in b:
        p.v += 10
    print("for", [p.v for p in b.items])
    for q in bag_gen(b):
        q.v += 100
    print("generator", [p.v for p in b.items])

    w = Words()
    for s in w:
        print("for str", s)
    print("comprehension", [s.upper() for s in w], [n * 2 for n in Count(1)])
    print("generator str", list(words_gen(w)))

    print("own class", list(count_gen(Count(2))), list(maybe_gen(Count(1))))
    print("generic", list(pair_gen(Pair(3, 4))), [n for n in Pair("a", "b")])
    print("async", asyncio.run(total(Count(2), w)))
    print("async nested", asyncio.run(nested(Count(1), w)))

    print("async crossed", asyncio.run(crossed(w)))

    # `__iter__` hands back the object: its own `__next__` is stepped.
    print("self", list(down_gen(Down(3))), [n for n in Down(2)])
    part_views.main()
    part_dispatch.main()
    part_owned.main()
    part_positions.main()


main()
