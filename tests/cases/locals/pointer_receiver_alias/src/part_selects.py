# The Optional-pointer select `(a if c else b).o` at the other positions
# (method, generator, async body; module level and the module-global arm
# live in main.py), and an arm holding the Optional's storage (a loop
# variable over `list[H | None]`), which lifts to the pointer; and a member
# read off a borrowing await's result.
from __future__ import annotations
import asyncio
from typing import Iterator
from tpy import Ptr, int32
from fixtures import H, Repo, ptr, on


class Finder:
    k: int32

    def __init__(self) -> None:
        self.k = 30

    def bump(self, r: Repo, c: bool) -> None:
        # Method.
        o = (r.find(1) if c else r.find(2)).o  # tpyc: warning(/None access/)
        if o is not None:
            o.n += self.k


class ARepo:
    h1: H

    def __init__(self) -> None:
        self.h1 = H(1)

    async def afind(self, k: int32) -> H | None:
        return self.h1


async def await_leaf(r: ARepo) -> int32:
    # A member read off a borrowing await's result: the pointee's member.
    o = (await r.afind(1)).o  # tpyc: warning(/None access/)
    if o is not None:
        o.n += 7
    return on(r.h1)


def gen_find(r: Repo, c: bool) -> Iterator[int32]:
    # Generator: the alias survives a suspension.
    o = (r.find(1) if c else r.find(2)).o  # tpyc: warning(/None access/)
    yield 1
    if o is not None:
        o.n += 3


async def async_find(r: Repo, c: bool) -> int32:
    # Async body: the alias survives an await.
    o = (r.find(1) if c else r.find(2)).o  # tpyc: warning(/None access/)
    await asyncio.sleep(0)
    if o is not None:
        o.n += 400
        return o.n
    return -1


def loop_arm(hs: list[H | None], q: H | None, c: bool) -> int32:
    for p in hs:
        # The loop variable holds the list's stored optional.
        o = (p if c else q).o  # tpyc: warning(/None access/)
        if o is not None:
            o.n += 20
    first = hs[0]
    return on(first) if first is not None else -1


def loop_none_arm(hs: list[H | None], c: bool) -> int32:
    for p in hs:
        o = (p if c else None).o  # tpyc: warning(/None access/)
        if o is not None:
            o.n += 20
    first = hs[0]
    return on(first) if first is not None else -1


def ptr_list_select(hs: list[Ptr[H]], c: bool) -> None:
    # A select of `Ptr` elements: a member of the pointee.
    o = (hs[0] if c else hs[1]).o  # tpyc: ok
    if o is not None:
        o.n += 9


def main() -> None:
    r = Repo()
    Finder().bump(r, True)
    print("method select", on(r.h1), on(r.h2))
    for _ in gen_find(r, False):
        pass
    print("gen select", on(r.h1), on(r.h2))
    print("async select", asyncio.run(async_find(r, True)), on(r.h1))
    print("await leaf", asyncio.run(await_leaf(ARepo())))
    q = H(3)
    hs: list[H | None] = [H(5)]
    print("loop arm", loop_arm(hs, q, True))
    print("loop none arm", loop_none_arm(hs, True))
    a = H(1)
    b = H(2)
    ps: list[Ptr[H]] = []
    ps.append(ptr(a))
    ps.append(ptr(b))
    ptr_list_select(ps, False)
    print("ptr list select", on(a), on(b))
