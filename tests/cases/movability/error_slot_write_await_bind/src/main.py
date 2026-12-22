# An `async def` local bound from an `await` lives in the frame, so the
# awaited value moves there: refused for @nomove ("Movability").
import asyncio
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


async def make(n: int32) -> Own[P]:
    return P(n)


async def use() -> int32:
    p = await make(4)  # tpyc: error(/cannot move a P into 'p' here/)
    await asyncio.sleep(0)
    return p.n


print(asyncio.run(use()))
