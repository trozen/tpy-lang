# A `for` loop storing its numbers into a variable of a wider type: the variable
# keeps that type, so adding BIG to it after the loop does not overflow.
import asyncio
from typing import Final, Iterator

from tpy import float32, int32, int64, uint32

BIG: Final[int64] = 5000000000


def declared(k: int32) -> int64:
    b: int64 = 0
    for b in range(k):  # int32 into int64
        pass
    return b + BIG


def parameter(k: int32, b: int64) -> int64:
    for b in range(k):  # int32 into int64
        pass
    return b + BIG


def no_round_keeps_the_value(b: int64) -> int64:
    for b in range(int32(0)):  # no round: `b` keeps the caller's number
        pass
    return b


def to_float(k: int32) -> float:
    f: float = 0.5
    for f in range(k):  # int32 into float
        pass
    return f / 4


def to_int(k: int32) -> int:
    n: int = 0
    for n in range(k):  # int32 into int
        pass
    return n + 100000000000000000000


def elements(us: list[uint32], fs: list[float32]) -> float:
    b: int64 = 0
    for b in us:  # uint32 into int64
        pass
    print("elements", b + BIG)
    f: float = 0.0
    for f in fs:  # float32 into float
        pass
    return f


def literals() -> int64:
    b: int64 = 0
    for b in [1, 2]:  # the default int into int64
        pass
    return b + BIG


def widened_later(k: int32, n: int64) -> int64:
    x = 0
    for x in range(k):  # int32 into int64, which only `x = n` decides
        pass
    last = x
    x = n
    return last + x


def widened_in_body(xs: list[int32], n: int64) -> int64:
    total: int64 = 0
    for x in xs:  # int32 into int64, which only `x = n` decides
        total += x
        x = n
        total += x
    return total


def generator(k: int32) -> Iterator[int64]:
    b: int64 = 0
    for b in range(k):  # int32 into int64
        yield b + BIG


class Ticks:
    left: int32

    def __init__(self, left: int32):
        self.left = left

    def __aiter__(self) -> "Ticks":
        return self

    async def __anext__(self) -> int32:
        if self.left == 0:
            raise StopAsyncIteration
        self.left -= 1
        return self.left + 7


async def awaited() -> int64:
    b: int64 = 0
    async for b in Ticks(2):  # int32 into int64
        pass
    return b + BIG


g: int64 = 0
for g in range(3):  # int32 into the module's int64
    pass


def main() -> None:
    print("declared", declared(3))
    print("parameter", parameter(3, 9))
    print("no_round", no_round_keeps_the_value(BIG))
    print("to_float", to_float(3))
    print("to_int", to_int(3))
    last = elements([1, 4000000000], [0.5, 1.5])
    print("elements", last)
    print("literals", literals())
    print("widened_later", widened_later(3, BIG))
    print("widened_in_body", widened_in_body([1, 2], BIG))
    for v in generator(2):
        print("generator", v)
    print("awaited", asyncio.run(awaited()))
    print("module", g + BIG)


main()
