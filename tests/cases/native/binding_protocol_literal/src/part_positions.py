# The literal at a binding's protocol parameter, at the positions a call
# can stand in: a method body, a generator, a coroutine, a comprehension,
# a closure.
import asyncio
from typing import Iterator
from native_lib import ext_len, Reader, Bag


class Runner:
    r: Reader

    def __init__(self) -> None:
        self.r = Reader()

    def run(self) -> None:
        # method body
        print("pos method:", self.r.read("xx"), ext_len("xx"))  # tpyc: ok


def gen() -> Iterator[int]:
    r = Reader()
    # generator
    yield ext_len("xx") + r.read("xx")  # tpyc: ok


async def co() -> None:
    b = Bag()
    # coroutine
    print("pos async:", ext_len("xx"), "xx" in b)  # tpyc: ok


def main() -> None:
    Runner().run()
    for v in gen():
        print("pos gen:", v)
    asyncio.run(co())
    r = Reader()
    # comprehension
    print("pos comp:", [r["xx"] for _ in range(2)])  # tpyc: ok

    def inner() -> int:
        # closure
        return ext_len("xx") + r.read("xx")  # tpyc: ok
    print("pos closure:", inner())
