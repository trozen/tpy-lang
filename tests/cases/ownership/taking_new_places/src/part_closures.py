# A closure's captures: silent where the closure refers to the variable, as
# CPython's does, or takes it over at its last use. The object is written after
# the closure exists, and through it.
import asyncio
from typing import Callable, Iterator
from tpy import Fn, Own, int32

from fixtures import P


def run(f: Fn[[], int32]) -> int32:
    return f()


def bump(p: P) -> int32:
    p.v += 10
    return p.v


def referring(p: P) -> None:
    def add() -> int32:
        return bump(p)
    print("reference", run(lambda: bump(p)), add(), p.v)  # tpyc: ok
    p.v = 0
    print("reference", run(lambda: p.v), add(), p.v)  # tpyc: ok


# A parameter's object outlives the closure, which refers to it.
def lent(p: P) -> Callable[[], int32]:
    def add() -> int32:  # tpyc: ok
        return bump(p)
    return add


def moved() -> Callable[[], int32]:
    p = P(1)
    p.v = 5
    def add() -> int32:  # tpyc: ok
        return bump(p)
    return add


def moved_param(p: Own[P]) -> Callable[[], int32]:
    def add() -> int32:  # tpyc: ok
        return bump(p)
    return add


# The returned closure takes over the one it calls, and with it `p`.
def moved_closure() -> Callable[[], int32]:
    p = P(1)
    def add() -> int32:
        return bump(p)
    def twice() -> int32:  # tpyc: ok
        add()
        return add()
    return twice


def nested(p: P) -> None:
    print("nested", run(lambda: run(lambda: bump(p))), p.v)  # tpyc: ok


def in_comprehension(ps: list[P]) -> None:
    print("comprehension", [run(lambda: bump(p)) for p in ps], ps[0].v)  # tpyc: ok


class Holder:
    p: P

    def __init__(self) -> None:
        self.p = P(1)

    def add(self, q: P) -> int32:
        return run(lambda: bump(self.p) + bump(q))  # tpyc: ok


def generated(p: P) -> Iterator[int32]:
    yield run(lambda: bump(p))  # tpyc: ok
    yield run(lambda: bump(p))  # tpyc: ok


async def awaited(p: P) -> int32:
    await asyncio.sleep(0)
    return run(lambda: bump(p))  # tpyc: ok


def main() -> None:
    p = P(1)
    referring(p)
    f = lent(p)
    p.v = 20
    print("lent", f(), p.v)
    g = moved()
    h = moved_param(P(7))
    k = moved_closure()
    print("moved", g(), g(), h(), h(), k(), k())
    nested(p)
    in_comprehension([P(2)])
    o = Holder()
    print("method", o.add(p), o.p.v, p.v)
    for n in generated(p):
        print("generator", n, p.v)
    print("async", asyncio.run(awaited(p)), p.v)
