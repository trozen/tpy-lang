# A `@readonly` generator and a `@readonly async def` take a readonly
# protocol, union and pack argument as their spelled twins do. The caller
# mutates the object between the yields, and before the task's frame reads
# it after its await; a copy made at the call would not show the change.
import asyncio
from typing import Iterator
from fixtures import HasW, P
from tpy import readonly, int32


@readonly
def widths_ro(p: HasW) -> Iterator[int32]:
    yield p.width()
    yield p.width()


def widths_ex(p: readonly[HasW]) -> Iterator[int32]:
    yield p.width()
    yield p.width()


@readonly
def union_gen_ro(x: P | int32) -> Iterator[int32]:
    for _ in range(2):
        yield x.w if isinstance(x, P) else x


def union_gen_ex(x: readonly[P | int32]) -> Iterator[int32]:
    for _ in range(2):
        yield x.w if isinstance(x, P) else x


@readonly
def pack_gen_ro(*ps: P) -> Iterator[int32]:
    for _ in range(2):
        yield ps[0].w + ps[1].w


def pack_gen_ex(*ps: readonly[P]) -> Iterator[int32]:
    for _ in range(2):
        yield ps[0].w + ps[1].w


# `r` and `u` are readonly views of the object `p` writes.
def gen_steps(r: readonly[P], u: readonly[P | int32], p: P) -> None:
    out: list[int32] = []
    for v in widths_ro(r):  # tpyc: ok
        out.append(v)
        p.w += 10
    for v in widths_ex(r):
        out.append(v)
        p.w += 10
    for v in union_gen_ro(u):  # tpyc: ok
        out.append(v)
        p.w += 10
    for v in union_gen_ex(u):
        out.append(v)
        p.w += 10
    for v in pack_gen_ro(r, r):  # tpyc: ok
        out.append(v)
        p.w += 10
    for v in pack_gen_ex(r, r):
        out.append(v)
        p.w += 10
    print("generator", out)


# `async def` takes no `*args` yet, so no pack here.
@readonly
async def later_ro(p: HasW, x: P | int32) -> int32:
    await asyncio.sleep(0)
    return p.width() + (x.w if isinstance(x, P) else x)


async def later_ex(p: readonly[HasW], x: readonly[P | int32]) -> int32:
    await asyncio.sleep(0)
    return p.width() + (x.w if isinstance(x, P) else x)


async def bump(p: P) -> None:
    p.w += 100


async def async_steps(r: readonly[P], u: readonly[P | int32], p: P) -> None:
    ta = asyncio.create_task(later_ro(r, u))  # tpyc: ok
    await bump(p)
    a = await ta
    tb = asyncio.create_task(later_ex(r, u))
    await bump(p)
    b = await tb
    print("async", a, b)


def main() -> None:
    p = P(1)
    u: P | int32 = p
    gen_steps(p, u, p)
    asyncio.run(async_steps(p, u, p))
