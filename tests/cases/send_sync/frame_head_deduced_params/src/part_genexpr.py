# A generator expression capturing a structural-protocol parameter: its frame
# head deduces the capture beside the source.
import asyncio
from typing import Iterator, Protocol
from tpy import int32


class HasVal(Protocol):
    def val(self) -> int32: ...


class Meter:
    calls: int32

    def __init__(self) -> None:
        self.calls = 0

    def val(self) -> int32:
        self.calls += 1
        return 2


def stream() -> Iterator[int32]:
    yield 1
    yield 2


def total(b: HasVal) -> int32:
    # genexpr: captures `b`, which each element's `b.val()` call mutates
    return sum(x * b.val() for x in stream())  # tpyc: ok


# genexpr in a generator: its frame nests in the generator's frame
def gen_total(b: HasVal) -> Iterator[int32]:
    yield sum(x * b.val() for x in [1, 2])  # tpyc: ok


# genexpr in an async def: its frame nests in the coroutine's frame
async def async_total(b: HasVal) -> int32:
    await asyncio.sleep(0)
    return sum(x * b.val() for x in [1, 2])  # tpyc: ok


class Scaler:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    # genexpr in a method: captures the parameter beside `self`
    def total(self, b: HasVal) -> int32:
        return sum(x * b.val() * self.k for x in [1, 2])  # tpyc: ok

    # genexpr in a generator method: the same inside the method's frame
    def gen_total(self, b: HasVal) -> Iterator[int32]:
        yield sum(x * b.val() * self.k for x in [1, 2])  # tpyc: ok


def main() -> None:
    meter = Meter()
    print("genexpr total:", total(meter))
    # the capture bound the caller's meter: its calls are counted here
    print("genexpr calls:", meter.calls)
    for t in gen_total(meter):
        print("genexpr in generator:", t)
    print("genexpr in async:", asyncio.run(async_total(meter)))
    print("nested genexpr calls:", meter.calls)
    scaler = Scaler(3)
    print("genexpr in method:", scaler.total(meter))
    for t in scaler.gen_total(meter):
        print("genexpr in generator method:", t)
    print("method genexpr calls:", meter.calls)
