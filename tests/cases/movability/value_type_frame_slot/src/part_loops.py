# Frame locals of value types whose `__init__` does unprinted work stay
# plain frame fields: tuple-unpacking loops, a walrus rebind, a lambda capture.
import asyncio
from datetime import timedelta
from typing import Callable, Iterator
from tpy import ValueType, int32, int64


class V(ValueType):
    x: int32

    def __init__(self, x: int32 = 0) -> None:
        self.x = x + 0


def tuple_loop(ps: list[tuple[V, int32]]) -> Iterator[int32]:
    # A tuple-unpacking loop over a list.
    for v, m in ps:
        yield v.x + m


def dict_items(d: dict[int32, timedelta]) -> Iterator[int64]:
    # `dict.items()` unpacked into its key and a timedelta.
    for k, td in d.items():
        yield td.seconds + k


def enumerated(tds: list[timedelta]) -> Iterator[int64]:
    # `enumerate()` unpacked into an index and a timedelta.
    for i, td in enumerate(tds):
        yield td.seconds + i


class Pairs:
    i: int32

    def __init__(self) -> None:
        self.i = 0

    def __aiter__(self) -> "Pairs":
        return self

    async def __anext__(self) -> tuple[timedelta, int32]:
        if self.i >= 2:
            raise StopAsyncIteration()
        self.i += 1
        return (timedelta(hours=self.i), self.i)


async def async_pairs() -> int64:
    # `async for` unpacking a tuple holding a timedelta.
    total: int64 = 0
    async for d, k in Pairs():
        total += d.seconds + k
    return total


def walrus_rebind() -> Iterator[int32]:
    # A walrus rebinding an existing generator local.
    p = V(1)
    yield (p := V(2)).x
    yield p.x


def apply(f: Callable[[int32], int32], i: int32) -> int32:
    return f(i)


def lambda_capture() -> Iterator[int32]:
    # A lambda capturing a generator local.
    p = V(3)
    yield apply(lambda i: p.x + i, 1)
    yield p.x


def main() -> None:
    print("tuple_loop", list(tuple_loop([(V(1), 10), (V(2), 20)])))
    print("dict_items", list(dict_items({1: timedelta(hours=1)})))
    print("enumerated", list(enumerated([timedelta(hours=1),
                                         timedelta(hours=2)])))
    print("async_pairs", asyncio.run(async_pairs()))
    print("walrus_rebind", list(walrus_rebind()))
    print("lambda_capture", list(lambda_capture()))
