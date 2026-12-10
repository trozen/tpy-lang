# sibling_arm_annotation: resumable frames -- a generator, an async def, and
# two generator shapes whose frame slot joins a record binding with the
# declared Optional across a yield.
import asyncio
from typing import Iterator
from tpy import int32
from fixtures import A, make_holder


def gen_float(c: bool) -> Iterator[float]:
    # generator: the frame's one slot is the declared float.
    if c:
        x = 3  # tpyc: type(float)
        yield x / 2
    else:
        x: float = 0.5
        yield x
    yield x / 2


async def co_float(c: bool) -> float:
    # async def: the same across an await.
    if c:
        x = 5  # tpyc: type(float)
        await asyncio.sleep(0)
    else:
        x: float = 0.5
        await asyncio.sleep(0)
    return x / 2


def gen_rebind_after_join(c: bool) -> Iterator[int32]:
    # `p = A(1)` beside `p: A | None = None` across a yield, then a
    # borrowed field store after the join.
    if c:
        p = A(1)  # tpyc: ok
        yield 0
    else:
        p: A | None = None
        yield 1
    p = make_holder(5).o
    yield 99 if p is None else p.n


def gen_walrus_alias(c: bool, a: A) -> Iterator[int32]:
    # a walrus after a yield beside the declared Optional; the mutation
    # through it reaches `a`.
    if c:
        yield 1
        k = (p := a).n  # tpyc: ok
    else:
        p: A | None = None
        k = 0
        yield 0
    if p is not None:
        p.n += 1
    yield k


def main() -> None:
    print("gen", list(gen_float(True)), list(gen_float(False)))
    print("async", asyncio.run(co_float(True)), asyncio.run(co_float(False)))
    print("gen_d1", list(gen_rebind_after_join(True)),
          list(gen_rebind_after_join(False)))
    a = A(5)
    print("gen_d2", list(gen_walrus_alias(True, a)), a.n,
          list(gen_walrus_alias(False, a)), a.n)
