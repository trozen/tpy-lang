# A nested def after branch declarations in a generator or async body: the
# local the branches declare is a frame member and still lowers.
import asyncio
from typing import Iterator
from tpy import int32


def arm_across(k: int32) -> Iterator[int32]:
    if k == 1:
        yield 0
    elif k == 2:
        # arm_across: the `elif` is the whole `else`, so each arm declares `x`
        # itself; `x` is read across a `yield`, then a nested def follows.
        x = [2]  # tpyc: ok
        yield 1
        yield x[0]
    else:
        x = [3, 4]
        yield 1
        yield x[1]

    def g() -> int32:
        return 7
    yield g()


async def async_branch(c: bool) -> int:
    if c:
        y = 1
    else:
        y = 2

    # async_branch: the nested def captures `y` across an `await`.
    def g() -> int:  # tpyc: ok
        return y
    await asyncio.sleep(0)
    return g()


def gen_branch(c: bool) -> Iterator[int]:
    if c:
        y = 1
    else:
        y = 2

    # gen_branch: the nested def captures `y`; the rebind after the first
    # `yield` shows through it.
    def g() -> int:  # tpyc: ok
        return y
    yield g()
    y = 5
    yield g()


def main() -> None:
    for item in arm_across(2):
        print("arm_across:", item)
    for item in arm_across(3):
        print("arm_across:", item)
    print("async_branch:", asyncio.run(async_branch(True)))
    for v in gen_branch(False):
        print("gen_branch:", v)
