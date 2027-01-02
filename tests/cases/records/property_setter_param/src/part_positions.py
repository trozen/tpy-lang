# The positions a property store is written at. `Lend.b` adds 10 to the object
# it is lent, which the caller's name must show.
import asyncio
from typing import Iterator
from tpy import error_return, int32, Ptr, ReturnException
from fixtures import B, Lend


class Problem(Exception, ReturnException):
    pass


class Sub(Lend):
    pass


class Holder:
    h: Lend

    def __init__(self, x: B) -> None:
        self.h = Lend()
        # A constructor body.
        self.h.b = x

    def go(self, x: B) -> None:
        self.h.b = x


def through_ptr(p: Ptr[Lend], x: B) -> None:
    p.b = x


def gen(h: Lend, x: B) -> Iterator[int32]:
    h.b = x
    yield x.n
    # A local the frame keeps across the yield.
    y = B(1)
    yield 0
    h.b = y
    yield y.n


async def co(h: Lend, x: B) -> None:
    await asyncio.sleep(0)
    h.b = x
    await asyncio.sleep(0)
    h.b = x


@error_return(Problem)
def checked(h: Lend, x: B) -> int32:
    h.b = x
    return x.n


class Ctx:
    def __enter__(self) -> int32:
        return 1

    def __exit__(self, et, ev, tb) -> None:
        pass


def blocks(h: Lend, x: B, k: int32) -> None:
    with Ctx():
        h.b = x
    print("with", x.n)
    try:
        h.b = x
    finally:
        h.b = x
    print("try", x.n)
    match k:
        case 1:
            h.b = x
        case _:
            pass
    print("match", x.n)

    def inner() -> None:
        h.b = x

    inner()
    print("closure", x.n)


def values(h: Lend, x: B, z: B, f: bool) -> None:
    h.b = x if f else z
    print("conditional", x.n, z.n)
    y = h.b = x
    y.n += 1
    print("chain", x.n)
    xs = [B(1), B(2)]
    h.b = xs[0]
    print("element", xs[0].n)
    for e in xs:
        h.b = e
    print("loop", [e.n for e in xs])


def main() -> None:
    x = B(0)
    o = Holder(x)
    print("constructor", x.n)
    o.go(x)
    print("method", x.n)
    h = Lend()
    through_ptr(h, x)
    print("ptr", x.n)
    s = Sub()
    s.b = x
    print("inherited", x.n)
    print("generator", list(gen(h, x)), x.n)
    asyncio.run(co(h, x))
    print("async", x.n)
    try:
        print("error_return", checked(h, x))
    except Problem:
        print("unreachable")
    blocks(h, x, 1)
    values(h, x, B(1), True)
