# Storing a readonly object into a field copies it, with the copy warning: each
# section writes through the field, then prints the field and the unchanged source.
import asyncio
from typing import Iterator
from tpy import Ptr, int32, readonly
from fixtures import Box, Holder
import part_items
import part_optional
import part_positions
import part_tuples


def store(h: Holder, x: readonly[Box]) -> None:
    h.b = x  # tpyc: warning(/copies Box into field; use copy\(\)/)
    h.b.n = 9


def store_member(h: Holder, src: readonly[Holder]) -> None:
    h.b = src.b  # tpyc: warning(/copies Box into field/)
    h.b.n = 10


class Built:
    b: Box
    bs: list[Box]

    def __init__(self, x: readonly[Box], xs: readonly[list[Box]]) -> None:
        self.b = x  # tpyc: warning(/copies Box into field/)
        self.bs = xs  # tpyc: warning(/copies list\[Box\] into field/)

    def keep(self, x: readonly[Box]) -> None:
        self.b = x  # tpyc: warning(/copies Box into field/)


class Cell[T]:
    v: T

    def __init__(self, v: readonly[T]) -> None:
        self.v = v  # tpyc: warning(/copy T into field/)


def chain(g: Holder, h: Holder, x: readonly[Box]) -> None:
    g.b = h.b = x  # tpyc: warning(/copy of Box/)


def through_ptr(p: Ptr[Holder], x: readonly[Box]) -> None:
    p.b = x  # tpyc: warning(/copies Box into field/)


def steps(h: Holder, x: readonly[Box]) -> Iterator[int32]:
    h.b = x  # tpyc: warning(/copies Box into field/)
    yield h.b.n
    h.b.n = 14
    yield h.b.n


async def later(h: Holder, x: readonly[Box]) -> None:
    h.b = x  # tpyc: warning(/copies Box into field/)
    h.b.n = 15


def last_use() -> None:
    # The store is the last use of `z`, but `q` still names the object: a
    # readonly source is copied, never moved.
    p = Built(Box(1), [Box(2), Box(3)])
    z: readonly[Built] = p
    q: readonly[Built] = z
    w = Wrap(p)
    w.f = z  # tpyc: warning(/copies Built into field/)
    print("last use", len(w.f.bs), len(q.bs))


class Wrap:
    f: Built

    def __init__(self, f: readonly[Built]) -> None:
        self.f = f  # tpyc: warning(/copies Built into field/)


def main() -> None:
    b = Box(1)
    h = Holder(0)
    store(h, b)
    print("function", h.b.n, b.n)

    src = Holder(2)
    store_member(h, src)
    print("member", h.b.n, src.b.n)

    xs = [Box(3)]
    t = Built(b, xs)
    t.b.n = 11
    t.bs[0].n = 12
    print("constructor", t.b.n, b.n, t.bs[0].n, xs[0].n)
    t.keep(b)
    t.b.n = 13
    print("method", t.b.n, b.n)

    c = Cell(xs)
    c.v[0].n = 16
    print("generic", c.v[0].n, xs[0].n)

    g = Holder(0)
    chain(g, h, b)
    g.b.n = 17
    print("chain", g.b.n, h.b.n, b.n)

    through_ptr(h, b)
    h.b.n = 18
    print("pointer", h.b.n, b.n)

    for v in steps(h, b):
        print("generator", v, b.n)

    asyncio.run(later(h, b))
    print("async", h.b.n, b.n)

    last_use()
    part_optional.main()
    part_tuples.main()
    part_positions.main()
    part_items.main()


main()

# A module-level store.
top_box = Box(1)
top: readonly[Box] = top_box
top_holder = Holder(0)
top_holder.b = top  # tpyc: warning(/copies Box into field/)
top_holder.b.n = 60
print("module", top_holder.b.n, top_box.n)
