# A generator / async frame local bound to an existing reference object aliases
# it at its first binding and at a rebinding after a suspension, as in CPython.
import asyncio
from typing import Iterator

from tpy import int32

import part_forms
import part_params
import part_arms
import part_getitem
import part_own
from fixtures import H, P


# first binding: each local aliases its source across the yield
def decl_gen(d: P, h: H, c: bool) -> Iterator[int32]:
    o = d  # tpyc: ok
    v = h.pp  # tpyc: ok
    j = h.geth().a  # tpyc: ok
    x = h.xs[0] if c else h.xs[1]  # tpyc: ok
    yield 0
    o.n += 100
    v.n += 10
    j.n += 1
    x.n += 1000
    yield d.n


async def decl_co(d: P, h: H, c: bool) -> int32:
    o = d  # tpyc: ok
    v = h.pp  # tpyc: ok
    j = h.geth().a  # tpyc: ok
    x = h.xs[0] if c else h.xs[1]  # tpyc: ok
    await asyncio.sleep(0)
    o.n += 100
    v.n += 10
    j.n += 1
    x.n += 1000
    return d.n


# rebinding after a suspension: the local re-points at the new source
def rebind_gen(d: P, h: H, c: bool) -> Iterator[int32]:
    v = h.a
    v.n += 1
    yield v.n
    v = d  # tpyc: ok
    v.n += 1
    yield v.n
    v = h.pp  # tpyc: ok
    v.n += 1
    yield v.n
    v = h.xs[0] if c else h.xs[1]  # tpyc: ok
    v.n += 1
    yield v.n


async def rebind_co(d: P, h: H) -> int32:
    v = h.a
    await asyncio.sleep(0)
    v = d  # tpyc: ok
    await asyncio.sleep(0)
    v.n += 5
    v = h.geth().a  # tpyc: ok
    v.n += 5
    return v.n


def main() -> None:
    d = P(7)
    h = H()
    for n in decl_gen(d, h, False):
        print("decl gen:", n)
    print("decl gen:", d.n, h.a.n, h.xs[0].n, h.xs[1].n)
    d2 = P(7)
    h2 = H()
    print("decl co:", asyncio.run(decl_co(d2, h2, True)))
    print("decl co:", d2.n, h2.a.n, h2.xs[0].n, h2.xs[1].n)
    d3 = P(20)
    h3 = H()
    for n in rebind_gen(d3, h3, True):
        print("rebind gen:", n)
    print("rebind gen:", d3.n, h3.a.n, h3.xs[0].n)
    d4 = P(30)
    h4 = H()
    print("rebind co:", asyncio.run(rebind_co(d4, h4)))
    print("rebind co:", d4.n, h4.a.n)
    part_params.main()
    part_forms.main()
    part_arms.main()
    part_getitem.main()
    part_own.main()


main()
