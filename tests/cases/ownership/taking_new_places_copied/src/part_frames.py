# The same places inside a generator, a coroutine and an `@error_return` body.
import asyncio
from typing import Callable, Iterator
from tpy import ReturnException, error_return, int32

from fixtures import Count, D, E, P, W, fields, twice


class Negative(Exception, ReturnException):
    pass


def generator() -> Iterator[int32]:
    p = P(1)
    d = D(p=p, n=1)  # tpyc: warning(/copies P into owned storage/)
    p.v = 9
    yield d["p"].v
    c = Count()
    twice(c)  # tpyc: warning(/copies Count into owned storage/)
    yield c.n
    e = E(1)
    try:
        raise e  # tpyc: warning(/copies E into owned storage/)
    except E as g:
        g.n = 9
    yield e.n
    xs: list[P] = []
    xs.append(q := p)  # tpyc: warning(/copies P into owned storage/)
    xs[0].v = 7
    yield q.v
    v = W(0)
    w = W(0)
    v.a = w.a = P(1)  # tpyc: warning(/each place gets its own copy of P/)
    ps = [P(1)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    yield len(ps)
    v.a.v = ps[0].v = 9
    yield w.a.v + ps[1].v


async def coroutine() -> int32:
    p = P(1)
    fields(p=p, n=1)  # tpyc: warning(/copies P into owned storage/)
    await asyncio.sleep(0)
    c = Count()
    f: Callable[[], int32] = c  # tpyc: warning(/copies Count into owned storage/)
    f()
    v = W(0)
    w = W(0)
    v.a = w.a = P(1)  # tpyc: warning(/each place gets its own copy of P/)
    ps = [P(1)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    await asyncio.sleep(0)
    v.a.v = ps[0].v = 9
    return p.v * 100 + c.n * 10 + w.a.v + ps[1].v


async def fails(e: E, n: int32) -> int32:
    if n > 0:
        raise e  # tpyc: warning(/copies E into owned storage/)
    return n


async def catches() -> int32:
    e = E(1)
    try:
        await fails(e, 1)
    except E as c:
        c.n = 9
    return e.n


@error_return(Negative)
def checked(n: int32) -> int32:
    if n < 0:
        raise Negative
    p = P(1)
    d = D(p=p, n=n)  # tpyc: warning(/copies P into owned storage/)
    p.v = 9
    c = Count()
    twice(c)  # tpyc: warning(/copies Count into owned storage/)
    v = W(0)
    w = W(0)
    v.a = w.a = P(1)  # tpyc: warning(/each place gets its own copy of P/)
    ps = [P(1)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    v.a.v = ps[0].v = 9
    return d["p"].v * 100 + c.n * 10 + w.a.v + ps[1].v


def main() -> None:
    # CPython: 9 2 9 7 2 18
    for v in generator():
        print("generator", v)
    # CPython: 10128
    print("coroutine", asyncio.run(coroutine()))
    # CPython: 9
    print("raise in a coroutine", asyncio.run(catches()))
    try:
        # CPython: 938
        print("checked", checked(1))
    except Negative:
        print("not reached")
