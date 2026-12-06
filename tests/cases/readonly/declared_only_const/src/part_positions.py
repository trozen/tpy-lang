# The remaining positions of the declared-only rule: each passes a temporary
# and an lvalue where it can, and observes a write after the boundary.
import asyncio
from typing import Protocol

from tpy import Ptr, ValueType, int32, readonly


class Cell:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __iadd__(self, k: int) -> "Cell":
        self.n += k
        return self


class Get(Protocol):
    def get(self) -> int: ...


class Reads:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @readonly
    def get(self) -> int:
        return self.n


class Pt(ValueType):
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    # A value type's member is const; its list parameter is not.
    def push_to(self, out: list[int32]) -> None:
        out.append(self.x)  # tpyc: ok


async def touch_async(c: Cell) -> int:
    # An async body takes its parameter as declared (mutable).
    await asyncio.sleep(0)
    c.n += 1  # tpyc: ok
    return c.n


def big_loop(xs: list[int]) -> int:
    total = 0
    # A BigInt loop variable nothing writes binds `const BigInt&`.
    for x in xs:  # tpyc: ok
        total += x
    return total


def tuple_loop(ts: list[tuple[Cell, int]]) -> None:
    # A tuple of records lends the element: the write reaches the list.
    for t in ts:
        t[0].n += t[1]  # tpyc: ok


def via_bound[T: Get](g: T) -> int:
    return g.get()


def bound_readonly(r: readonly[Reads]) -> int:
    # A readonly argument meets `T: Get` through a `@readonly` get.
    return via_bound(r)  # tpyc: ok


def ptr_of(c: readonly[Cell]) -> Ptr[readonly[Cell]]:
    return c


def first_ptr(*ps: Ptr[readonly[Cell]]) -> int:
    # A pack of read-only pointers spells their declared const once.
    return ps[0].n  # tpyc: ok


def main() -> None:
    c = Cell(1)
    print("async", asyncio.run(touch_async(c)), c.n)
    d = Cell(5)
    # The in-place operator writes the object the name refers to.
    d += 3  # tpyc: ok
    print("inplace", d.n)
    print("big loop", big_loop([10**20, 1]))
    ts = [(Cell(1), 2)]
    tuple_loop(ts)
    print("tuple loop", ts[0][0].n)
    out: list[int32] = []
    Pt(4).push_to(out)
    print("value member", out)
    print("bound readonly", bound_readonly(Reads(6)))
    print("ptr pack", first_ptr(ptr_of(c)))
