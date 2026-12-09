# Generator and coroutine: a Final passed to an owned parameter. The frame
# constructor takes an owned parameter as an rvalue reference, so the Final
# passes as its prvalue copy, explicit and as a default alike.
import asyncio
from typing import Final, Iterator
from tpy import Own, int32, int64

B: Final[int32] = 3


def gen(b: Own[int32]) -> Iterator[int32]:
    yield b


async def coro(b: Own[int32]) -> int32:
    return b


async def gval[T](hint: T, x: Own[T]) -> Own[T]:
    return x


def ggen[T](hint: T, x: Own[T]) -> Iterator[Own[T]]:
    yield x


# Generic generator: the default is the Final itself.
def ggen_d[T](hint: T, x: Own[T] = B) -> Iterator[Own[T]]:  # tpyc: ok
    yield x


# Concrete generator.
def gen_d(x: Own[int32] = B) -> Iterator[int32]:  # tpyc: ok
    yield x


# Widening generator and coroutine: the int32 Final at an Own[int64].
def gen_w(x: Own[int64] = B) -> Iterator[int64]:  # tpyc: ok
    yield x


async def co_w(x: Own[int64] = B) -> int64:  # tpyc: ok
    return x


# Generic coroutine, awaited inline: the frame constructor takes the default.
async def gval_d[T](hint: T, x: Own[T] = B) -> Own[T]:  # tpyc: ok
    return x


# The synthetic `async with` / `async for` suspensions build the frame with
# no argument for the owned parameter: the constructor's default fills it.
class Cm:
    async def __aenter__(self, x: Own[int32] = B) -> int32:  # tpyc: ok
        return x

    async def __aexit__(self, a: None, b: None, c: None,
                        d: Own[int32] = B) -> bool:  # tpyc: ok
        print("default-aexit", d)
        return False


class Counter:
    i: int32

    def __init__(self) -> None:
        self.i = 0

    async def __anext__(self, step: Own[int32] = B) -> int32:  # tpyc: ok
        self.i += step
        if self.i > 6:
            raise StopAsyncIteration
        return self.i


# Generator method: the owned parameter defaults to the Final.
class Gm:
    def g(self, x: Own[int32] = B) -> Iterator[int32]:  # tpyc: ok
        yield x


class Counts:
    def __aiter__(self) -> Own[Counter]:
        return Counter()


async def run() -> None:
    # An awaited call builds the frame in place.
    print("async", await coro(B))  # tpyc: ok
    print("generic-async", await gval(1, B))  # tpyc: ok
    print("default-widen-async", await co_w())
    print("default-generic-async", await gval_d(1))
    async with Cm() as v:
        print("default-aenter", v)
    async for i in Counts():
        print("default-anext", i)


def main() -> None:
    print("generator", list(gen(B)), list(ggen(1, B)))  # tpyc: ok
    print("default-generic-gen", list(ggen_d(1)))
    print("default-gen", list(gen_d()))
    print("default-widen-gen", list(gen_w()))
    print("default-gen-method", list(Gm().g()), list(Gm().g(5)))
    asyncio.run(run())
