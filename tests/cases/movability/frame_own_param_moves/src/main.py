# Owned generator / coroutine parameters of a type with a user `__move__`:
# pins how many moves each handoff into the frame runs (the frame
# constructor takes the owned parameter as an rvalue reference).
import asyncio
from typing import Iterator
from tpy import Own, int32


class Mover:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __move__(self, other: Own["Mover"]) -> None:
        print("move", other.n)
        self.n = other.n

    def __del__(self) -> None:
        pass


def gen(m: Own[Mover]) -> Iterator[int32]:  # tpyc: warning(/never consumed/)
    yield m.n


def gen_g[T](x: Own[T]) -> Iterator[Own[T]]:
    yield x


async def co(m: Own[Mover]) -> int32:  # tpyc: warning(/never consumed/)
    return m.n


async def co_g[T](x: Own[T]) -> Own[T]:
    return x


async def run() -> None:
    # Awaited inline: the frame is built in place.
    print("co", await co(Mover(3)))
    # A held coroutine handle, awaited later.
    t = co(Mover(4))
    print("co-handle", await t)
    print("co_g", (await co_g(Mover(5))).n)


def main() -> None:
    # Concrete and generic generator frames.
    for v in gen(Mover(1)):
        print("gen", v)
    for m in gen_g(Mover(2)):
        print("gen_g", m.n)
    asyncio.run(run())


main()
