# The chain binding at other positions: a method (`self.o.q`), a generator
# (bound before a yield, written after resume), an async body, a closure.
import asyncio
from typing import Iterator
from tpy import int32
from fixtures import Mid, Holder


class Owner:
    o: Mid | None

    def __init__(self, v: int32) -> None:
        self.o = Mid(v)

    def bump(self) -> None:
        if self.o is not None:
            q = self.o.q  # tpyc: ok
            if q is not None:
                q.v += 100
            print("method", self.o.q is not None)  # tpyc: ok


def gen(h: Holder) -> Iterator[int32]:
    assert h.o is not None
    # The pointer lives in the frame across the yield.
    q = h.o.q  # tpyc: ok
    yield 1
    if q is not None:
        q.v = 55
        yield q.v


async def run_async(h: Holder) -> int32:
    assert h.o is not None
    q = h.o.q  # tpyc: ok
    r = h.m.r  # tpyc: ok
    await asyncio.sleep(0)
    if q is not None:
        q.v = 77
    r.v = 78
    return 0


def closure(h: Holder) -> None:
    def bump() -> None:
        if h.o is not None:
            q = h.o.q  # tpyc: ok
            if q is not None:
                q.v += 1

    bump()
    bump()
    if h.o is not None and h.o.q is not None:
        print("closure", h.o.q.v)


def main() -> None:
    w = Owner(1)
    w.bump()
    if w.o is not None and w.o.q is not None:
        print("method", w.o.q.v)
    h = Holder(2)
    for v in gen(h):
        print("generator", v)
    if h.o is not None and h.o.q is not None:
        print("generator", h.o.q.v)
    a = Holder(3)
    asyncio.run(run_async(a))
    if a.o is not None and a.o.q is not None:
        print("async", a.o.q.v, a.m.r.v)
    closure(Holder(4))
