# `async with m` over an imported manager whose `__aenter__` writes it writes `m`
# (loop rule: docs/LANGUAGE_FEATURES.md "Generators"), as `await m.__aenter__()` does.
import asyncio
from typing import Iterator
from part_manager import M


def walk(xs: list[int]) -> Iterator[int]:
    for x in xs:
        yield x


async def use(m: M) -> None:
    async with m:
        print("in")


def frame(m: M) -> Iterator[int]:
    for i in range(2):
        it = walk(m.xs)  # tpyc: error(/the loop calls 'use', which may write 'm'/)
        asyncio.run(use(m))
        yield i


def main() -> None:
    for x in frame(M()):
        print(x)


main()
