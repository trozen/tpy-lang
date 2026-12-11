# Renders kept: forwarders and shims keep the source name; a generator's or
# async def's own rebound parameter is an owned frame field (no rename).
import asyncio
from typing import Iterator

from tpy import dispatch, int32


class R:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    # The str variant renames; the forwarder named `m` keeps `s`.
    @dispatch
    def m(self, s: str) -> None:
        s = s + "x"  # tpyc: ok
        print("dispatch", s)

    @dispatch
    def m(self, s: int32) -> None:
        print("dispatch", s)

    # The call operator's shim forwards by the source name.
    def __call__(self, s: str) -> str:
        s = s + "()"  # tpyc: ok
        return s


def plain(s: str, n: int, b: bytes) -> None:
    s = s + "y"  # tpyc: ok
    n = n + 1
    b = b + b"!"
    print("plain", s, n, b)


def gen(s: str, n: int) -> Iterator[str]:
    yield s
    s = s + "!"  # tpyc: ok
    n = n + 1
    yield s + str(n)


# An async def rebinding its own str parameter: the owned frame field.
async def co(s: str) -> str:
    await asyncio.sleep(0)
    s = s + "!"  # tpyc: ok
    return s


def mark(n: int32) -> int32:
    print("ctor_order", n)
    return n


class Base:
    x: int32

    def __init__(self) -> None:
        self.x = 0


# A constructor that writes an inherited field, initializes its own field
# through a printing call, then rebinds an int32 parameter: the calls run in
# source order (1, 2, then 12).
class Derived(Base):
    y: int32

    def __init__(self, n: int32) -> None:
        super().__init__()
        self.x = mark(1)
        self.y = mark(n)
        n = n + 10  # tpyc: ok
        print("ctor_order", n)


def main() -> None:
    R().m("a")
    R().m(3)
    r = R()
    print("shim", r("c"))
    plain("a", 1, b"z")
    for v in gen("g", 1):
        print("gen", v)
    print("async", asyncio.run(co("c")))
    Derived(2)
