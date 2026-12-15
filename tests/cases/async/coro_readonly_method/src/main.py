# A for loop over a `self` field in a `@readonly` async method, after an
# await: the loop variable is bound once per iteration and reads through self.
import asyncio
from tpy import int32, readonly


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Container:
    items: list[Item]

    def __init__(self) -> None:
        self.items = []
        self.items.append(Item(1))
        self.items.append(Item(2))
        self.items.append(Item(3))

    @readonly
    async def total(self) -> int32:
        s: int32 = 0
        await asyncio.sleep(0)
        for it in self.items:
            s += it.n
        return s


async def driver() -> None:
    c = Container()
    print(await c.total())


asyncio.run(driver())
