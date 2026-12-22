# A return inside a `try` whose `finally` awaits moves its value into the
# coroutine's frame: refused for a @nomove value ("Movability").
import asyncio
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


async def answer() -> Own[P]:
    try:  # tpyc: error(/cannot return a P from this try: P is not movable .marked @nomove./)
        await asyncio.sleep(0)
        return P(9)
    finally:
        await asyncio.sleep(0)


async def main() -> None:
    print((await answer()).n)


asyncio.run(main())
