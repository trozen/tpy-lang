# Loops over a `T` element source at `T = readonly[C]`: each read-only loop
# variable builds and is a borrow of the caller's element, so a write
# through the caller's mutable alias `m` AFTER the binding shows.
import asyncio
from typing import Iterable, Iterator, Protocol
from tpy import int32, readonly, copy, Send, Sync


class Get(Protocol):
    def get(self) -> int32: ...


class C:
    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def get(self) -> int32:
        return self.n


# The manager holds its own copy; its `__enter__` lends it.
class Lend[T]:
    x: T

    def __init__(self, x: T) -> None:
        self.x = copy(x)

    def __enter__(self) -> T:
        return self.x

    def __exit__(self, a: None, b: None, c: None) -> None:
        pass


def rev[T: Get](xs: list[T], m: C) -> int32:
    s = 0
    for x in reversed(xs):  # a loop variable over `reversed`  # tpyc: ok
        m.n += 100
        s = s * 1000 + x.get()
    return s


def zipped[T: Get](xs: list[T], m: C) -> int32:
    s = 0
    for x, y in zip(xs, xs):  # each unpacked member of a `zip` step  # tpyc: ok
        m.n += 100
        s += x.get() + y.get()
    return s


class Walk:
    def enum[T: Get](self, xs: list[T], m: C) -> int32:
        s = 0
        for i, x in enumerate(xs):  # a method's enumerate head  # tpyc: ok
            m.n += 100
            s += (i + 1) * x.get()
        return s


def gen_enum[T: Get](xs: list[T], m: C) -> Iterator[int32]:
    for i, x in enumerate(xs):  # a generator frame's enumerate member  # tpyc: ok
        m.n += 100
        yield (i + 1) * x.get()


def gen_rev[T: Get](xs: list[T], m: C) -> Iterator[int32]:
    for x in reversed(xs):  # a generator frame's step pointer  # tpyc: ok
        m.n += 100
        yield x.get()


def gen_zip[T: Get](xs: list[T], m: C) -> Iterator[int32]:
    for x, y in zip(xs, xs):  # a generator frame's `zip` members  # tpyc: ok
        m.n += 100
        yield x.get() + y.get()


def gen_iter[T: Get](xs: Iterable[T], m: C) -> Iterator[int32]:
    for x in xs:  # a generator frame's `next_elem_t` loop variable  # tpyc: ok
        m.n += 100
        yield x.get()


def gen_with[T: Get](x: T) -> Iterator[int32]:
    with Lend[T](x) as t:  # a frame `with` target over an open `T`  # tpyc: ok
        yield 0
        yield t.get()


async def co_rev[T: Get](xs: list[T], m: C) -> int32:
    s = 0
    for x in reversed(xs):  # a coroutine frame's step pointer  # tpyc: ok
        await asyncio.sleep(0)
        m.n += 100
        s = s * 1000 + x.get()
    return s


async def co_iter[T: Get](xs: Iterable[T], m: C) -> int32:
    s = 0
    for x in xs:  # a coroutine frame's `next_elem_t` loop variable  # tpyc: ok
        await asyncio.sleep(0)
        m.n += 100
        s = s * 1000 + x.get()
    return s


def iter_loop[T: Get](xs: Iterable[T], m: C) -> int32:
    s = 0
    for x in xs:  # a plain function's iterator-protocol loop variable  # tpyc: ok
        m.n += 100
        s = s * 1000 + x.get()
    return s


async def co_with[T: Get](x: T, m: C) -> int32:
    with Lend[T](x) as t:  # a coroutine frame's `with` target over `T`  # tpyc: ok
        await asyncio.sleep(0)
        m.n += 100  # the manager's own copy does not see it
        return t.get()


def send_loop[T: Get](xs: list[Send[T]], m: C) -> int32:
    s = 0
    for x in xs:  # a loop variable over `Send[T]` elements  # tpyc: ok
        m.n += 100
        s = s * 1000 + x.get()
    return s


def gen_sync_loop[T: Get](xs: list[Sync[T]], m: C) -> Iterator[int32]:
    for x in xs:  # a generator frame's loop over `Sync[T]`  # tpyc: ok
        m.n += 100
        yield x.get()


def run(xs: list[readonly[C]], m: C) -> None:
    print("loops", rev(xs, m), zipped(xs, m), Walk().enum(xs, m))
    print("loops gen", list(gen_enum(xs, m)), list(gen_rev(xs, m)),
          list(gen_zip(xs, m)), list(gen_iter(xs, m)),
          list(gen_with(xs[0])))
    print("loops async", asyncio.run(co_rev(xs, m)),
          asyncio.run(co_iter(xs, m)))
    print("loops iter", iter_loop(xs, m))
    print("loops async with", asyncio.run(co_with(xs[0], m)))
    print("loops send", send_loop(xs, m), list(gen_sync_loop(xs, m)))


def main() -> None:
    cs = [C(1), C(2)]
    run(cs, cs[0])
