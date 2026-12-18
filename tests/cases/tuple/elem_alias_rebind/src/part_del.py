# `del` of a rebound pointer local, at every binder and body kind, never moves
# out of what another binding owns.
import asyncio
from typing import Iterator

from tpy import int32

from fixtures import Box, BoxErr, H, first


# del: an owned slot, then re-pointed at a parameter
def del_own_then_borrow(q: Box, c: bool) -> None:
    a = Box(1)
    if c:
        a = q
    del a  # tpyc: ok
    print("del_own_then_borrow", len(q.xs))


# del: an unpack target re-pointed
def del_unpack(q: Box) -> None:
    b = Box(1)
    t = (b, 1)
    a, k = t
    a = q
    del a
    print("del_unpack", len(b.xs), len(q.xs), k)


# del: born from a list element
def del_list_elem() -> None:
    ps = [Box(1), Box(2)]
    p = ps[0]
    p = ps[1]
    del p
    print("del_list_elem", len(ps[0].xs), len(ps[1].xs))


# del: born from a borrowing method call
def del_borrow_call(h: H) -> None:
    a = h.get_b()
    a = h.get_c()
    del a
    print("del_borrow_call", len(h.b.xs), len(h.c.xs))


# del: born from max / min, which hand back an operand
def del_max_min(x: Box, y: Box) -> None:
    a = max(x, y, key=lambda b: b.n)
    a = min(x, y, key=lambda b: b.n)
    del a
    print("del_max_min", len(x.xs), len(y.xs))


# del: born from a generic function returning an element
def del_generic(ps: list[Box], qs: list[Box]) -> None:
    a = first(ps)
    a = first(qs)
    del a
    print("del_generic", len(ps[0].xs), len(qs[0].xs))


# del: the rebound tuple element itself
def del_tuple_elem(p: tuple[Box, int32], q: Box) -> None:
    a = p[0]
    a = q
    del a
    print("del_tuple_elem", len(p[0].xs), len(q.xs))


# del: rebound from a nested def through nonlocal -- a parity section only:
# a reference local rebinds through nonlocal only to None
# (BUGS.md#nonlocal-reference-rebind-copies); the del only unbinds
# (BUGS.md#del-readonly-holder-unbind-only)
def del_nonlocal(q: Box) -> None:
    a: Box | None = Box(1)

    def g() -> None:
        nonlocal a
        a = None
    g()
    del a
    print("del_nonlocal", len(q.xs))


# del: every binding fresh -- the object is dropped at the del
def del_fresh_only(c: bool) -> None:
    a = Box(1)
    if c:
        a = Box(2)
    del a
    print("del_fresh_only done")


# del: a fresh-only local lent to another name first
def del_alias(c: bool) -> None:
    a = Box(1)
    if c:
        a = Box(2)
    b = a
    del a
    print("del_alias", len(b.xs), b.n)


# del: a fresh-only local kept in a list first
def del_keep(c: bool) -> None:
    a = Box(1)
    if c:
        a = Box(2)
    keep = [a]
    del a
    print("del_keep", len(keep[0].xs), keep[0].n)


# del inside a nested def: its own locals' bindings decide, not the
# enclosing body's -- a record local re-pointed at a captured name
def del_nested_record(b: Box) -> None:
    def inner() -> None:
        a = Box(9)
        a.n = 1
        a = b
        del a  # tpyc: ok
    inner()
    print("del_nested_record", len(b.xs))


# del inside a nested def: a rebound tuple element
def del_nested_elem(q: Box) -> None:
    def inner() -> None:
        t = (q, 1)
        a = t[0]
        a = q
        del a  # tpyc: ok
    inner()
    print("del_nested_elem", len(q.xs))


# del after binding targets other than an assignment: an augmented
# assignment, a `with` target over an owned slot, an `except` target and a
# walrus whose name is then re-pointed
def del_aug(q: Box) -> None:
    a = q
    a += Box(1)
    del a  # tpyc: ok
    print("del_targets aug", len(q.xs), q.n)


def del_with(m: Box) -> None:
    a = Box(1)
    a = Box(2)
    with m as a:  # tpyc: ok
        a.n += 1
    del a
    print("del_targets with", len(m.xs), m.n)


def del_except() -> None:
    n = 0
    try:
        raise BoxErr(4)
    except BoxErr as a:
        n = len(a.xs)
        del a  # tpyc: ok
    print("del_targets except", n)


def del_walrus(ps: list[Box]) -> None:
    if (a := Box(5)).n > 0:
        a = ps[0]
        del a  # tpyc: ok
    print("del_targets walrus", len(ps[0].xs))


# async: an element alias kept across an `await`, re-pointed at a local, then
# deleted
async def coro(p: tuple[Box, int32]) -> None:
    a = p[0]
    a.n = 4
    await asyncio.sleep(0)
    q = Box(9)
    a = q
    a.n = 11
    del a  # tpyc: ok
    print("async", p[0].n, len(p[0].xs), q.n, len(q.xs))


# generator: del of a frame pointer field that borrows -- a loop variable,
# an unpack target and a name alias
def gen_del(ps: list[Box], t: tuple[Box, int32]) -> Iterator[int32]:
    for a in ps:
        yield a.n
        del a  # tpyc: ok
    b, k = t
    yield k
    del b  # tpyc: ok
    w = Box(7)
    c = w
    yield c.n
    del c  # tpyc: ok
    yield len(w.xs)


# generator: del of an `except` target in a handler that suspends
def gen_except() -> Iterator[int32]:
    try:
        raise BoxErr(4)
    except BoxErr as a:
        yield len(a.xs)
        del a  # tpyc: ok
    yield 0


def main(b: Box) -> None:
    del_own_then_borrow(Box(2), True)
    del_unpack(Box(2))
    del_list_elem()
    del_borrow_call(H())
    del_max_min(Box(1), Box(2))
    del_generic([Box(1)], [Box(2)])
    del_tuple_elem((b, 1), Box(2))
    del_nonlocal(Box(2))
    del_fresh_only(True)
    del_alias(True)
    del_keep(True)
    del_nested_record(Box(2))
    del_nested_elem(Box(3))
    del_aug(Box(2))
    del_with(Box(3))
    del_except()
    del_walrus([Box(5)])
    asyncio.run(coro((b, 1)))
    ps = [Box(1), Box(2)]
    print("gen_del", list(gen_del(ps, (b, 6))), len(ps[0].xs), len(ps[1].xs),
          len(b.xs))
    print("gen_except", list(gen_except()))
