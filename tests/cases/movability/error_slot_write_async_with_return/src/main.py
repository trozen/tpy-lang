# A return inside an `async with` moves its value into the coroutine's frame
# while the exit awaits: refused for @nomove, with the `async with` escape.
import asyncio
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class CM:
    async def __aenter__(self) -> int32:
        return 1

    async def __aexit__(self, exc_type: None, exc_val: None, exc_tb: None) -> None:
        pass


async def answer() -> Own[P]:
    async with CM() as _:  # tpyc: error(/cannot return a P from this async with: P is not movable .marked @nomove./)
        return P(1)


async def main() -> None:
    print((await answer()).n)


asyncio.run(main())
