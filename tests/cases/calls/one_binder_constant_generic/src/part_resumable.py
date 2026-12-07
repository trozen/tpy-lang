# A constant generic `N` read in a resumable body -- generator, async and
# genexpr frames -- reads as in a plain method.
import asyncio
from typing import Iterator

from tpy import int32


class Ring[N: int]:
    def gen(self) -> Iterator[int32]:
        for i in range(2):
            yield N + i  # tpyc: ok

    async def get(self) -> int32:
        a = N  # tpyc: ok
        await asyncio.sleep(0)
        # Read again after the suspension.
        return a + N  # tpyc: ok

    def gsum(self) -> int32:
        return sum(N for _ in range(2))  # tpyc: ok

    def plain(self, xs: list[int32]) -> int32:
        # A genexpr in an `N: int` class that does not read `N`.
        return sum(x for x in xs)  # tpyc: ok

    def rvalue(self) -> int32:
        # A genexpr over a temporary source.
        return sum(x + N for x in [1, 2])  # tpyc: ok

    def nested(self) -> int32:
        return sum(sum(N for _ in range(i)) for i in range(3))  # tpyc: ok

    def gen_genexpr(self) -> Iterator[int32]:
        yield sum(N for _ in range(2))  # tpyc: ok

    async def async_genexpr(self) -> int32:
        await asyncio.sleep(0)
        return sum(N for _ in range(2))  # tpyc: ok


async def run_async(r: Ring[5]) -> None:
    print("async", await r.get())
    print("async genexpr", await r.async_genexpr())


def main() -> None:
    r = Ring[5]()
    print("generator", list(r.gen()))
    print("genexpr", r.gsum())
    print("genexpr no read", r.plain([1, 2, 3]))
    print("genexpr rvalue", r.rvalue())
    print("genexpr nested", r.nested())
    print("generator genexpr", list(r.gen_genexpr()))
    asyncio.run(run_async(r))
