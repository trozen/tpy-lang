# An overload copy of a coroutine binds omitted parameters at its first
# resume, too late for a default computed at each call: refused.
import asyncio
from typing import overload
from tpy import ValueType, int32


class N(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


@overload
async def g(x: int32) -> int32: ...
@overload
async def g(x: int32, n: N) -> int32: ...
async def g(x: int32, n: N = N(7)) -> int32:  # tpyc: error(/Parameter 'n' of 'g' has a default computed at each call; an overloaded coroutine cannot take one: give it a constant default/)
    return x + n.v


def main() -> None:
    print(asyncio.run(g(0)))


main()
