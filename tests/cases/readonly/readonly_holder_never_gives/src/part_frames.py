# A readonly holder in a generator and in an async frame: its owning sinks
# copy across a suspension, as in a plain function.
import asyncio
from typing import Iterator

from tpy import Own, int32, readonly

from fixtures import A, show, take


def gen() -> Iterator[int32]:
    p: readonly[A] = A(40)
    yield 0
    yield take(p)  # tpyc: warning(/copies A into owned storage/)
    yield p.v


async def co() -> Own[A]:
    p: readonly[A] = A(41)
    await asyncio.sleep(0)
    print("async take", take(p))  # tpyc: warning(/copies A into owned storage/)
    await asyncio.sleep(0)
    return p  # tpyc: warning(/copies A into owned storage/)


def main() -> None:
    for v in gen():
        print("gen", v)
    show("async return", asyncio.run(co()))
