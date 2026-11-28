# `async for` over a readonly iterable runs its declared-readonly `__aiter__`.
import asyncio
from tpy import Own, readonly


class Counter:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    async def __anext__(self) -> int:
        if self.n <= 0:
            raise StopAsyncIteration
        self.n -= 1
        return self.n


class Counts:
    start: int

    def __init__(self, start: int) -> None:
        self.start = start

    @readonly
    def __aiter__(self) -> Own[Counter]:
        return Counter(self.start)


async def total(c: readonly[Counts]) -> int:
    s = 0
    async for x in c:  # tpyc: ok
        s += x
    return s


async def run() -> None:
    print("async for", await total(Counts(4)))


def main() -> None:
    asyncio.run(run())
