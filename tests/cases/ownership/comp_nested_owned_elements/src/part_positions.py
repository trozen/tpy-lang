# The same copy in every kind of body.
import asyncio
from typing import Iterator
from tpy import int32
from fixtures import P, ps, show


class Holder:
    rows: list[list[P]]

    def __init__(self):
        self.rows = [[p for _ in range(2)] for p in ps()]  # tpyc: warning(/copies P into owned storage/)

    def method(self) -> None:
        show("method", [[p for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)


def generator() -> Iterator[int32]:
    yield 1
    show("generator", [[p for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)


async def awaited() -> None:
    await asyncio.sleep(0)
    show("async", [[p for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)


def closure() -> None:
    def inner() -> None:
        show("nested def", [[p for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)
    inner()


def generic[T](x: T) -> None:
    show("generic", [[p for _ in range(2)] for p in ps()])  # tpyc: warning(/copies P into owned storage/)
    print(x)


def main() -> None:
    h = Holder()
    show("constructor", h.rows)
    h.method()
    print(list(generator()))
    asyncio.run(awaited())
    closure()
    generic(1)
    generic("a")
