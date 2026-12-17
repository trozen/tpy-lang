# Resumable frames: a generator taking an `Own[readonly[A]]` parameter, and
# an awaited readonly result bound to a name, returned at a mutable owned
# result (a fresh `return await` is refused).
import asyncio
from typing import Iterator

from tpy import Own, int32, readonly

from fixtures import A, show, take


def gen(a: Own[readonly[A]]) -> Iterator[int32]:
    yield 0
    yield take(a)  # tpyc: warning(/copies A into owned storage/)


async def amk(v: int32) -> Own[readonly[A]]:
    return A(v)


async def await_return() -> Own[A]:
    x = await amk(2)
    return x  # tpyc: warning(/copies A into owned storage/)


def main() -> None:
    for v in gen(A(1)):
        print("gen", v)
    show("await return", asyncio.run(await_return()))
