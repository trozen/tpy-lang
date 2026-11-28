# `async for` over a readonly iterable runs its `__aiter__`, which must be
# declared readonly.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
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

    def __aiter__(self) -> Own[Counter]:
        return Counter(self.start)


async def total(c: readonly[Counts]) -> int:
    s = 0
    async for x in c:  # tpyc: error(/Cannot call non-readonly method '__aiter__' on readonly reference: 'Counts.__aiter__' is not declared readonly/)
        s += x
    return s


async def main() -> None:
    print(await total(Counts(3)))


asyncio.run(main())
