# dict.get(key, default) in generator and coroutine frames.
import asyncio
from typing import Iterator
from tpy import int32, readonly
from fixtures import P, W


# generator frame: the borrow is held across a yield
def gen(d: dict[str, P], fb: P) -> Iterator[int32]:
    v = d.get("a", fb)  # tpyc: ok
    yield v.n
    v.n += 1
    yield v.n
    # a walrus in a frame condition holds the same alias: the stored value
    # on a hit, the default itself on a miss
    if (w := d.get("a", fb)).n > 0:  # tpyc: ok
        w.n += 1
    if (u := d.get("zz", fb)).n > 0:  # tpyc: ok
        u.n += 1


# async frame: the borrow is held in the coroutine
async def co(d: dict[str, P], fb: P) -> int32:
    v = d.get("a", fb)  # tpyc: ok
    v.n += 1
    if (w := d.get("a", fb)).n > 0:  # tpyc: ok
        await asyncio.sleep(0)
        w.n += 1
    if (u := d.get("zz", fb)).n > 0:  # tpyc: ok
        await asyncio.sleep(0)
        u.n += 1
    return v.n


def ro_gen(d: readonly[dict[str, P]], fb: P) -> Iterator[int32]:
    v = d.get("a", fb)  # tpyc: type(/readonly/)
    yield v.n
    yield v.n
    # a frame-condition walrus off a readonly receiver is read-only too (the
    # type annotation cannot name a walrus target, so it reads a local of it)
    if (w := d.get("a", fb)).n > 0:  # tpyc: ok
        r = w  # tpyc: type(/readonly/)
        yield r.n


# only reads: the coroutine is the only task of its `asyncio.run`, so no
# other task runs at `await asyncio.sleep(0)` and nothing writes `d` while
# it is suspended
async def ro_co(d: readonly[dict[str, P]], fb: P) -> int32:
    v = d.get("a", fb)  # tpyc: type(/readonly/)
    await asyncio.sleep(0)
    return v.n


# the same empty-container store in a generator body: the frame's dict holds
# a copy of the temporary default
def owned_empty_gen(wd: dict[str, W]) -> Iterator[int32]:
    e = {}
    e["k"] = wd.get("zz", W(5))  # tpyc: warning(/copies W into container/)
    junk = [W(77), W(88)]
    yield e["k"].n + len(junk)
    yield e["k"].pad[3]


# a comprehension in a generator body: owned slot, a warned copy, as master
def owned_gen(d: dict[str, P], fb: P) -> Iterator[int32]:
    xs = [d.get(k, fb) for k in ["a", "zz"]]  # tpyc: warning(/copies P into owned storage/)
    yield xs[0].n
    yield xs[1].n
