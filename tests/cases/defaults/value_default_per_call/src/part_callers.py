# A per-call default is filled the same way at every caller position, each
# caller holding a local named like the class the default builds: the
# filled `Leaf(7)` still builds this module's class.
import asyncio
from typing import Callable, Iterator, Protocol
from tpy import ReturnException, ValueType, dynamic, error_return, int64


class Leaf(ValueType):
    v: int64

    def __init__(self, v: int64) -> None:
        self.v = v


class Box(ValueType):
    leaf: Leaf

    def __init__(self, leaf: Leaf) -> None:
        self.leaf = leaf


def leafy(d: Leaf = Leaf(7)) -> int64:  # tpyc: ok
    return d.v


async def boxed(b: Box = Box(Leaf(8))) -> int64:  # tpyc: ok
    await asyncio.sleep(0)
    return b.leaf.v


# keyword-only
def kw(*, d: Leaf = Leaf(6)) -> int64:  # tpyc: ok
    return d.v


@dynamic
class Meter(Protocol):
    def read(self, d: Leaf) -> int64: ...


class Gauge:
    def __init__(self) -> None:
        pass

    # A @dynamic conformer: the adapter passes `d`; a TPy call omitting it
    # fills it.
    def read(self, d: Leaf = Leaf(9)) -> int64:  # tpyc: ok
        return d.v


def through(m: Meter) -> int64:
    return m.read(Leaf(4)) + Gauge().read()


class Ctx:
    def __init__(self) -> None:
        pass

    def __enter__(self) -> int64:
        return 10

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


class Failed(Exception, ReturnException):
    pass


def comprehension() -> None:
    Leaf = 2
    # comprehension
    print("comp", [leafy() + i for i in range(Leaf)])


def closure() -> None:
    Leaf = 3
    # lambda and closure
    f: Callable[[], int64] = lambda: leafy() + Leaf

    def inner() -> int64:
        return leafy() + Leaf

    print("closure", f(), inner())


def guarded() -> None:
    Leaf = 4
    try:
        n = leafy()
    finally:
        # try/finally
        print("finally", leafy() + Leaf)
    match Leaf:
        case 4:
            # match arm
            print("match", n + leafy())
        case _:
            pass


def with_body() -> None:
    Leaf = 6
    with Ctx() as base:
        # context-manager body
        print("with", leafy() + base + Leaf)


@error_return(Failed)
def fallible(fail: bool) -> int64:
    Leaf = 7
    if fail:
        raise Failed
    # @error_return body
    return leafy() + Leaf


def gen() -> Iterator[int64]:
    Leaf = 5
    # generator body
    yield leafy() + Leaf


async def coro() -> int64:
    Leaf = 1
    # async body: the awaited call's filled argument too
    return await boxed() + leafy() + Leaf


def main() -> None:
    comprehension()
    closure()
    guarded()
    with_body()
    try:
        print("error_return", fallible(False))
        fallible(True)
    except Failed:
        print("error_return raised")
    print("gen", list(gen()))
    print("async", asyncio.run(coro()))
    print("kw", kw(), kw(d=Leaf(1)))
    print("dynamic", through(Gauge()))
