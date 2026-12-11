# A recursive alias's wrapper local re-pointed at another wrapper value takes
# its address (a plain `T*`), in a generator, `async def` and plain function.
import asyncio
from typing import Iterator
from tpy import int32
from fixtures import Json, MaybeTree, mk


def seq() -> Iterator[int32]:
    yield 0
    s0 = mk(2)
    s1 = mk(3)
    x = s0
    x = s1  # tpyc: ok
    if isinstance(x, list):
        x.append(9)  # written through the reseated alias: s1 sees it
    n = 0
    m = 0
    if isinstance(s1, list):
        n = len(s1)
    if isinstance(s0, list):
        m = len(s0)
    yield n
    yield m


# a wrapper PARAMETER source: the frame local aliases the caller's value
def param_gen(p: Json) -> Iterator[int32]:
    s0 = mk(2)
    x = s0
    yield 0
    x = p  # tpyc: ok
    if isinstance(x, list):
        x.append(7)
    yield 1


async def param_co(p: Json) -> int32:
    x = p  # tpyc: ok
    await asyncio.sleep(0)
    if isinstance(x, list):
        x.append(7)
    return 0


# plain-function twin of the reseat: the local is a pointer re-pointed at s1
def sync_reseat(p: Json) -> int32:
    s0 = mk(2)
    s1 = mk(3)
    x = s0
    x = s1  # tpyc: ok
    if isinstance(x, list):
        x.append(9)
    x = p  # tpyc: ok
    if isinstance(x, list):
        x.append(7)
    n = 0
    if isinstance(s1, list):
        n = len(s1)
    if isinstance(p, list):
        n += 10 * len(p)
    return n


# a GENERIC wrapper local re-pointed at another existing wrapper: the frame
# and the plain local alike take its address (only None is refused there);
# the read goes through the pointer, since `isinstance` on a generic alias
# is decided statically (BUGS.md#isinstance-generic-recursive-alias-false)
def generic_gen() -> Iterator[int32]:
    s0: MaybeTree[int32] = 1
    s1: MaybeTree[int32] = 2
    x = s0
    yield 0
    x = s1  # tpyc: ok
    xs: list[MaybeTree[int32]] = []
    # the list owns its elements: the borrowed alias is copied in
    xs.append(x)  # tpyc: warning(/copies MaybeTree/)
    yield len(xs)
    yield 1 if x == s1 else 0  # the rebind took effect


def generic_sync(c: bool) -> int32:
    s0: MaybeTree[int32] = 1
    s1: MaybeTree[int32] = 2
    x = s0
    if c:
        x = s1  # tpyc: ok
    xs: list[MaybeTree[int32]] = []
    # the list owns its elements: the borrowed alias is copied in
    xs.append(x)  # tpyc: warning(/copies MaybeTree/)
    return len(xs) + (10 if x == s1 else 0)  # 10: the rebind took effect


def main() -> None:
    for n in seq():
        print("wrapper_reseat", n)
    q = mk(2)
    for n in param_gen(q):
        print("wrapper_param gen", n)
    if isinstance(q, list):
        print("wrapper_param gen len", len(q))
    r = mk(3)
    asyncio.run(param_co(r))
    if isinstance(r, list):
        print("wrapper_param co len", len(r))
    print("wrapper_sync", sync_reseat(mk(2)))
    for n in generic_gen():
        print("wrapper_generic gen", n)
    print("wrapper_generic sync", generic_sync(True))
