# A generic return waiting for an awaiting `finally` moves its value into the
# frame at a @nomove value type, as its concrete twin does ("Movability").
import asyncio
from tpy import int32, nomove, ValueType


@nomove
class V(ValueType):
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


async def lent_return_generic[T](p: T) -> T:
    try:  # tpyc: error(/cannot return a V from this try: at .lent_return_generic.V.. .called at main.py:21., V is not movable/)
        return p
    finally:
        await asyncio.sleep(0)


async def use() -> int32:
    return (await lent_return_generic(V(2))).n


print(asyncio.run(use()))
