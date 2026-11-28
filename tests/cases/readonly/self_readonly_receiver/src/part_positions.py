# `self: readonly[Self]` at the async-body, closure / lambda and
# comprehension positions: a readonly receiver runs it, the caller's `out`
# grows.
import asyncio
from typing import Self
from tpy import Fn, readonly


class Tally:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def add_to(self: readonly[Self], out: list[int]) -> int:  # tpyc: ok
        out.append(self.n)
        return len(out)


async def tally_async(t: readonly[Tally], out: list[int]) -> int:
    # async body: a readonly receiver held across the frame
    await asyncio.sleep(0)
    return t.add_to(out)


def tally_closure(t: readonly[Tally], out: list[int]) -> int:
    # closure: the readonly receiver is captured
    def run() -> int:
        return t.add_to(out)
    return run()


def call0(f: Fn[[], int]) -> int:
    return f()


def tally_lambda(t: readonly[Tally], out: list[int]) -> int:
    # lambda: the same receiver, captured by a lambda
    return call0(lambda: t.add_to(out))


def tally_comprehension(ts: readonly[list[Tally]], out: list[int]) -> int:
    # comprehension: each readonly element runs it
    sizes = [t.add_to(out) for t in ts]
    return sizes[-1]


def main() -> None:
    out: list[int] = []
    t = Tally(1)
    print("async:", asyncio.run(tally_async(t, out)), out)
    print("closure:", tally_closure(t, out), out)
    print("lambda:", tally_lambda(t, out), out)
    print("comprehension:", tally_comprehension([Tally(2), Tally(3)], out), out)
