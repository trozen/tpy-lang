# Per-call defaults at a generator's and a coroutine's parameters, which
# the frame keeps past the call; at a generic function's and class's
# type-parameter slots, and at an overload set's copies.
import asyncio
from typing import Iterator, overload
from tpy import ValueType, int64
from durs import Dur


def ticks(n: int64, step: Dur = Dur(2), first: Dur = Dur(3)) -> Iterator[int64]:  # tpyc: ok
    yield first.ms
    for i in range(n):
        yield step.ms * (i + 1)


async def later(d: Dur = Dur(4), k: Dur = Dur(3)) -> int64:  # tpyc: ok
    await asyncio.sleep(0)
    return d.ms + k.ms


# the factory keeps the constant default after the per-call one, as a
# function's declaration does
def stepped(d: Dur = Dur(1), k: int64 = 2) -> Iterator[int64]:  # tpyc: ok
    yield d.ms * k


async def stepped_later(d: Dur = Dur(1), k: int64 = 3) -> int64:  # tpyc: ok
    await asyncio.sleep(0)
    return d.ms * k


def first[T](x: T, d: T = Dur(3)) -> T:  # tpyc: ok
    return d


class Cell[T: ValueType]:
    def __init__(self, v: T = Dur(4)) -> None:  # tpyc: ok
        self.v = v


@overload
def span(n: int64, d: Dur = Dur(5)) -> int64: ...
@overload
def span(n: str, d: Dur = Dur(5)) -> int64: ...
def span(n: int64 | str, d: Dur = Dur(5)) -> int64:  # tpyc: ok
    return d.ms


# a copy whose stub omits a parameter binds the implementation's default:
# one computed at each call at a plain function's copy, a constant at a
# generator's (whose frame binds it at the first resume)
@overload
def omit(n: int64) -> int64: ...
@overload
def omit(n: int64, d: Dur) -> int64: ...
def omit(n: int64, d: Dur = Dur(3)) -> int64:  # tpyc: ok
    return n + d.ms


@overload
def omit_gen(n: int64) -> Iterator[int64]: ...
@overload
def omit_gen(n: int64, k: int64) -> Iterator[int64]: ...
def omit_gen(n: int64, k: int64 = 6) -> Iterator[int64]:  # tpyc: ok
    yield n + k


def main() -> None:
    print("gen", list(ticks(2)))
    print("async", asyncio.run(later()))
    print("suffix", list(stepped()), list(stepped(k=3)),
          asyncio.run(stepped_later()), asyncio.run(stepped_later(k=4)))
    print("generic", first(Dur(1)).ms, Cell[Dur]().v.ms)
    print("overload", span(1), span("a"))
    print("omitted", omit(1), omit(1, Dur(2)), list(omit_gen(1)),
          list(omit_gen(1, 2)))
