# A call macro's expansion stands in its call's slot before analysis, so it
# behaves and renders as the written-out code: `m_id(x)` is `x` at a local
# binding, a for source, an `Own` argument, a @nocopy argument at every
# position, and around an `await` (evaluated once); a walrus in an argument
# the expansion drops binds nothing at module level.
import asyncio
from typing import Callable, Iterator

from pm import discard, m_id
from tpy import Own, int32, nocopy


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@nocopy
class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


def take(p: Own[P]) -> Own[P]:
    return p


def bread(b: Box) -> int32:
    return b.n


def aliasing() -> None:
    q = P(1)
    # binds `q` itself, as `r = q`
    r = m_id(q)  # tpyc: ok
    r.n = 3
    print("alias", q.n)
    q2 = P(5)
    # moves `q2`, as `take(q2)`
    print("own", take(m_id(q2)).n)  # tpyc: ok


class Holder:
    box: Box

    def __init__(self) -> None:
        self.box = Box(8)

    def meth(self) -> int32:
        # method
        return bread(m_id(self.box))  # tpyc: ok


def gen(b: Box) -> Iterator[int32]:
    # generator
    yield bread(m_id(b))  # tpyc: ok


async def bval() -> int32:
    print("bval runs")
    return 4


async def aread(b: Box) -> int32:
    a = 0
    # async: `bval()` is awaited once
    x = m_id(a or await bval())  # tpyc: ok
    return bread(m_id(b)) + x  # tpyc: ok


def nocopy_positions() -> None:
    box = Box(7)
    # free function
    print("nocopy free", bread(m_id(box)))  # tpyc: ok
    print("nocopy method", Holder().meth())
    for v in gen(Box(9)):
        print("nocopy generator", v)
    v = asyncio.run(aread(Box(10)))
    print("nocopy async", v)
    boxes = [Box(1), Box(2)]
    # comprehension
    print("nocopy comprehension", [bread(m_id(b)) for b in boxes])  # tpyc: ok
    # lambda
    f: Callable[[Box], int32] = lambda b: bread(m_id(b))  # tpyc: ok
    print("nocopy lambda", f(boxes[0]))


# module level: the expansion drops the walrus, so the import is `x`'s only
# binding and is accepted (CPython binds `x` first; the import's value wins)
y = discard((x := 1))
from rebind_src import x  # tpyc: ok


def main() -> None:
    aliasing()
    nocopy_positions()
    print("walrus dropped", x, y)


main()
