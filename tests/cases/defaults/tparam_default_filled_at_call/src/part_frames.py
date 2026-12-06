# A filled `T()` default at a coroutine, a generic method and an open `U`:
# the frame's seat is built from the fresh value, so a move-only class works.
import asyncio
from typing import Iterator

from tpy import int32

from fixtures import Bumps, Cell, Solo


async def ab[T: Bumps](c: T = T()) -> int32:
    await asyncio.sleep(0)
    return c.bump()


async def amain() -> None:
    # async: each awaited call gets its own object
    print("async", await ab[Cell](), await ab[Cell]())  # tpyc: ok


class Pool[T: Bumps]:
    count: int32

    def __init__(self) -> None:
        self.count = 0

    def take(self, d: T = T()) -> int32:
        return d.bump()

    def gen(self, d: T = T()) -> Iterator[int32]:
        yield d.bump()
        yield d.bump()


def gen[T: Bumps](c: T = T()) -> Iterator[int32]:
    yield c.bump()
    yield c.bump()


def open_u[U: Bumps](u: U) -> int32:
    t = 0
    # open U: the generator's default is seated as `storage_t<U>{}`; the
    # fill warns (BUGS.md#type-param-default-warns-at-gap-fill)
    g = gen[U]()  # tpyc: warning(/T\(\) default-construction syntax is not supported in CPython/)
    for v in g:
        t += v
    return t + u.bump()


def main() -> None:
    asyncio.run(amain())
    p = Pool[Cell]()
    # method: the class's `T` is filled at the call
    print("method", p.take(), p.take())  # tpyc: ok
    mg = p.gen()  # tpyc: ok
    print("method generator", next(mg, -1), next(mg, -1))
    s = Solo()
    print("open U nocopy", open_u(s), s.n)
