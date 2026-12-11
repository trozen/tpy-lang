# Parameter and holder sources: list, readonly (written by the caller between
# resumes), a nested def's reference result, a readonly holder's `Ptr` pointee
# (field, call, class `__getitem__` and its explicit call), const neighbours
# (a field, an @auto_readonly getter, a builtin list element under readonly),
# an open-K list element and a part of a relayed generic step.
import asyncio
from typing import Iterator, Protocol

from tpy import Comparable, Ptr, auto_readonly, int32, readonly

from fixtures import H, P


# list parameter: the local aliases the caller's list
def list_gen(ls: list[int32]) -> Iterator[int32]:
    v = ls  # tpyc: ok
    yield len(v)
    v.append(9)
    yield len(ls)


async def list_co(ls: list[int32], ms: list[int32]) -> int32:
    v = ls  # tpyc: ok
    await asyncio.sleep(0)
    v.append(9)
    v = ms  # tpyc: ok
    v.append(8)
    return len(ls) + len(ms)


# readonly parameter: a const alias; the caller's mutable alias writes between
# resumes
def ro_gen(r: readonly[P]) -> Iterator[int32]:
    v = r  # tpyc: ok
    yield v.n
    yield v.n


async def ro_co(r: readonly[P], w: P) -> int32:
    v = r  # tpyc: ok
    await asyncio.sleep(0)
    w.n += 50
    return v.n


# nested def result: the local aliases the element the nested def returns
def nested_gen(xs: list[P]) -> Iterator[int32]:
    def get(zs: list[P]) -> P:
        return zs[0]

    y = get(xs)  # tpyc: ok
    yield 1
    y.n = 5
    yield xs[0].n


async def nested_co(xs: list[P]) -> int32:
    def get(zs: list[P]) -> P:
        return zs[0]

    y = get(xs)  # tpyc: ok
    await asyncio.sleep(0)
    y.n = 6
    return xs[0].n


# readonly holder reaching a mutable object through a `Ptr`: the pointee is
# not the holder's storage, so the local is a mutable alias of it, as in a
# plain function
class Inner:
    p: P

    def __init__(self) -> None:
        self.p = P(3)


class PtrH:
    ptr: Ptr[Inner]

    def __init__(self, i: Inner) -> None:
        self.ptr = i

    @readonly
    def get(self) -> Inner:
        return self.ptr

    @readonly
    def __getitem__(self, i: int32) -> Inner:
        return self.ptr


def ptr_ro_gen(h: readonly[PtrH]) -> Iterator[int32]:
    x = h.get().p  # tpyc: ok
    y = h.ptr.p  # tpyc: ok
    yield x.n
    x.n += 1  # written through the alias, seen through the holder
    yield h.get().p.n
    y.n += 10
    yield h.ptr.p.n


async def ptr_ro_co(h: readonly[PtrH]) -> int32:
    x = h.get().p  # tpyc: ok
    y = h.ptr.p  # tpyc: ok
    await asyncio.sleep(0)
    x.n += 1  # written through the alias, seen through the holder
    y.n += 10
    return h.get().p.n


# a subscript through class code is its `__getitem__` call: the pointee it
# hands back is mutable under the readonly holder, as the explicit call's is
def ptr_ro_sub_gen(h: readonly[PtrH]) -> Iterator[int32]:
    x = h[0].p  # tpyc: ok
    y = h.__getitem__(0).p  # tpyc: ok
    yield x.n
    x.n += 1  # written through the alias, seen through the holder
    yield h[0].p.n
    y.n += 10
    yield h.__getitem__(0).p.n


async def ptr_ro_sub_co(h: readonly[PtrH]) -> int32:
    x = h[0].p  # tpyc: ok
    y = h.__getitem__(0).p  # tpyc: ok
    await asyncio.sleep(0)
    x.n += 1  # written through the alias, seen through the holder
    y.n += 10
    return h[0].p.n


def ptr_ro_sub_sync(h: readonly[PtrH]) -> int32:
    x = h[0].p  # tpyc: ok
    x.n += 1  # written through the alias, seen through the holder
    return h[0].p.n


# const neighbours under a readonly holder: its own field, an @auto_readonly
# getter's result and a builtin list element stay const aliases
class RoH:
    inner: Inner
    ps: list[P]

    def __init__(self) -> None:
        self.inner = Inner()
        self.ps = [P(8)]

    @auto_readonly
    def ro_get(self) -> auto_readonly[Inner]:
        return self.inner


def ro_const_gen(h: readonly[RoH], ps: readonly[list[P]]) -> Iterator[int32]:
    x = h.inner.p  # tpyc: ok
    y = h.ro_get().p  # tpyc: ok
    z = ps[0]  # tpyc: ok
    yield 0
    yield x.n + y.n + z.n


# an open-K local bound from an element of a `list[K]` field, read after the
# yield (the element is not written meanwhile: a frame local of a value `K`
# aliases the element, BUGS.md#frame-bare-t-borrow-decl-open-result)
class Keys[K: Comparable]:
    keys: list[K]

    def __init__(self) -> None:
        self.keys = list()

    def walk(self) -> Iterator[K]:
        i = 0
        while i < len(self.keys):
            k: K = self.keys[i]  # tpyc: ok
            yield k
            if not (k < self.keys[i]):
                yield k
            i += 1


class HasA(Protocol):
    a: P


def each(hs: list[H]) -> Iterator[H]:
    for h in hs:
        yield h


# a part of a relayed step at an open `T`: the frame local aliases the
# step's field, so the caller's write through the yielded object reaches it
def part_alias_relay[T: HasA](it: Iterator[T]) -> Iterator[P]:
    for x in it:
        q = x.a  # tpyc: ok
        yield q


def main() -> None:
    ls = [1, 2]
    for n in list_gen(ls):
        print("list gen:", n)
    a = [1]
    b = [2, 3]
    print("list co:", asyncio.run(list_co(a, b)), a, b)
    p = P(4)
    for n in ro_gen(p):
        print("ro gen:", n)
        p.n += 1  # written through the caller's mutable alias between resumes
    q = P(4)
    print("ro co:", asyncio.run(ro_co(q, q)))
    xs = [P(1)]
    for n in nested_gen(xs):
        print("nested gen:", n)
    ys = [P(1)]
    print("nested co:", asyncio.run(nested_co(ys)), ys[0].n)
    i = Inner()
    for n in ptr_ro_gen(PtrH(i)):
        print("ptr ro gen:", n)
    print("ptr ro gen after:", i.p.n)
    j = Inner()
    print("ptr ro co:", asyncio.run(ptr_ro_co(PtrH(j))), j.p.n)
    s = Inner()
    for n in ptr_ro_sub_gen(PtrH(s)):
        print("ptr ro sub gen:", n)
    print("ptr ro sub gen after:", s.p.n)
    t = Inner()
    print("ptr ro sub co:", asyncio.run(ptr_ro_sub_co(PtrH(t))), t.p.n)
    u = Inner()
    print("ptr ro sub sync:", ptr_ro_sub_sync(PtrH(u)), u.p.n)
    rh = RoH()
    for n in ro_const_gen(rh, rh.ps):
        print("ro const gen:", n)
    ks = Keys[int32]()
    ks.keys.append(3)
    ks.keys.append(5)
    for n in ks.walk():
        print("open K element:", n)
    hs = [H(), H()]
    for r in part_alias_relay(each(hs)):
        r.n += 30  # written through the lent field
    print("part alias relay:", hs[0].a.n, hs[1].a.n)
