# Operators on a readonly object in the bodies that are not a plain function's:
# generator, coroutine, constructor, closure, context manager, try / finally,
# @error_return. A Meter counts the runs of its mutating variants.
import asyncio
from typing import Iterator
from tpy import ReturnException, error_return, int32, readonly
from fixtures import Vec, make
from meters import Meter
import meters


def gen(v: readonly[Vec]) -> Iterator[int32]:
    yield v + 1  # tpyc: ok
    w = make(20)
    yield 1 + v  # tpyc: ok
    yield -w  # tpyc: ok
    yield w + 1  # tpyc: ok


async def coro(v: readonly[Vec]) -> int32:
    m = meters.make(30)
    await asyncio.sleep(0)
    print("coroutine", v + 1, 1 + v, -v)  # tpyc: ok
    print("coroutine pair", m + 1, 1 + m, -m, m.go(), m.writes)  # tpyc: ok
    return v - 1  # tpyc: ok


async def run() -> None:
    v = Vec(3)
    print("coroutine result", await coro(v))


class Negative(Exception, ReturnException):
    pass


class Session:
    m: readonly[Meter]
    total: int32

    def __init__(self, m: readonly[Meter], n: int32) -> None:
        self.total = -m + (m + 1) + (1 + m)  # tpyc: ok
        self.m = Meter(n)

    def __enter__(self) -> int32:
        return -self.m  # tpyc: ok

    def __exit__(self, a, b, c) -> None:
        print("exit", 1 + self.m, self.m.writes)  # tpyc: ok


def closure() -> None:
    m = meters.make(4)

    def inner() -> int32:
        return -m + (m + 1) + (1 + m)  # tpyc: ok

    print("closure", inner(), m.writes)


def try_finally() -> None:
    m = meters.make(5)
    try:
        print("try", -m)  # tpyc: ok
    finally:
        print("finally", m + 1, m.writes)  # tpyc: ok


@error_return(Negative)
def checked(m: readonly[Meter], k: int32) -> int32:
    if k < 0:
        raise Negative
    return m + k  # tpyc: ok


def main() -> None:
    v = Vec(2)
    for x in gen(v):
        print("generator", x)
    asyncio.run(run())
    m = Meter(6)
    with Session(m, 2) as k:
        print("with", k)
    print("constructor", Session(m, 2).total, m.writes)
    closure()
    try_finally()
    try:
        print("error return", checked(m, 1), m.writes)
    except Negative:
        print("unexpected")
