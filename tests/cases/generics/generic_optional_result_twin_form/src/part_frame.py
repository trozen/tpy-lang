# Resumable frames: a `T | None` local of a generator or a coroutine is a
# field of the instantiation's form, and an async result is `Poll` of it;
# and the const trait-form locals and None spellings of a trait slot.
import asyncio
from typing import Iterator
from tpy import int32, readonly
from fixtures import C, opt, nothing, show


def gen[T](x: T) -> Iterator[bool]:  # tpyc: frame_send(no) frame_sync(no)
    q: T | None = None  # a frame field, empty first
    yield q is None
    q = x
    yield q is not None


def gen_ann[T](x: T) -> Iterator[bool]:
    p: T | None
    p = x  # the first write of an annotation-only frame field  # tpyc: ok
    yield p is None
    p = None
    yield p is None


def gen_ann_c(x: int32) -> Iterator[bool]:
    p: int32 | None
    p = x  # its concrete twin  # tpyc: ok
    yield p is None
    p = None
    yield p is None


def gen_ann_cls(c: C) -> Iterator[bool]:
    r: C | None
    r = c  # the concrete class twin: the frame field points at `c`  # tpyc: ok
    yield r is None
    if r is not None:
        r.n = 7  # writes through to the caller's object
    r = None
    yield r is None


async def coro_ann[T](x: T) -> T | None:
    p: T | None
    p = x  # an annotation-only coroutine frame field  # tpyc: ok
    await asyncio.sleep(0)
    return p


def gen2[T](x: T) -> Iterator[bool]:  # tpyc: frame_send(no) frame_sync(no)
    p = opt(x)
    yield p is None
    p = nothing(x)
    yield p is None


async def aopt[T](x: T) -> T | None:
    await asyncio.sleep(0)
    return x


async def anone[T](x: T) -> T | None:
    return None


async def aid[T](x: T) -> T:
    return x


async def await_bind[T](x: T) -> bool:
    # A borrowed await result, and an open `T` one, bind the trait-form
    # field as they are; an owned one is refused
    # (error_generic_optional_await_owned).
    p: T | None = await aopt(x)  # tpyc: ok
    q: T | None
    q = await aid(x)  # tpyc: ok
    return p is None or q is None


async def await_bind_c(c: C) -> bool:
    p: C | None
    p = await aopt(c)  # the concrete twin: the field points at `c`  # tpyc: ok
    if p is not None:
        p.n = 6  # writes through to the caller's object
    return p is None


async def aloc[T](x: T, keep: bool) -> bool:  # tpyc: frame_send(no) frame_sync(no)
    p = opt(x)
    if not keep:
        p = nothing(x)
    await asyncio.sleep(0)
    return p is not None


def guarded[T](x: T, fail: bool) -> T | None:
    try:
        if fail:
            raise ValueError("x")
        return x  # the same return path inside try / finally
    except ValueError:
        return None
    finally:
        print("try finally")


def try_local[T](x: T, fail: bool) -> T | None:
    p = opt(x)
    try:
        if fail:
            p = None
        return p  # a staged return of a trait local
    finally:
        print("try local finally")


class Ctx:
    def __enter__(self) -> "Ctx":
        return self

    def __exit__(self, a, b, c) -> None:
        print("with exit")


def with_ret[T](x: T, keep: bool) -> T | None:
    with Ctx():
        if keep:
            return opt(x)
        return None


async def amain() -> None:
    # async result
    print("async i", await aopt(3), await anone(3))
    print("async b", await aopt(False), await anone(False))
    c = C(1)
    rc = await aopt(c)
    if rc is not None:
        rc.n = 4
    print("async c", c.n)
    print("async ann", await coro_ann(3), await coro_ann(False))
    ra = await coro_ann(c)
    if ra is not None:
        ra.n = 8  # the field held across the await aliases `c`
    print("async ann c", c.n)
    print("frame async", await aloc(3, True), await aloc(3, False),
          await aloc(False, True), await aloc(False, False))
    print("await bind", await await_bind(3), await await_bind(False),
          await await_bind(C(1)))
    cb = C(1)
    print("await bind c", await await_bind_c(cb), cb.n)


def main() -> None:
    print("frame g", list(gen2(3)), list(gen2(False)), list(gen(3)),
          list(gen(False)))
    print("frame ann", list(gen_ann(3)), list(gen_ann("s")),
          list(gen_ann(C(1))), list(gen_ann_c(3)))
    cg = C(1)
    print("frame ann cls", list(gen_ann_cls(cg)), cg.n)
    asyncio.run(amain())
    gi = guarded(3, False)
    gn = guarded(3, True)
    gb = guarded(False, False)
    gbn = guarded(False, True)
    print("try", gi, gn, gb, gbn)
    ti = try_local(4, False)
    tn = try_local(4, True)
    tb = try_local(False, False)
    tbn = try_local(False, True)
    print("try local", ti, tn, tb, tbn)
    wi = with_ret(6, True)
    wn = with_ret(6, False)
    wb = with_ret(False, True)
    wbn = with_ret(False, False)
    print("try with", wi, wn, wb, wbn)


# Const trait-form locals and the None spellings of a trait slot: a local
# bound from a readonly source is `opt_val_or_cptr_t<T>` wherever it lives
# (a plain body, a branch predeclaration, a generator or coroutine frame),
# and None at a trait parameter or default from a generic body, a concrete
# caller and an explicit `T`.
def ro_opt[T](x: readonly[T]) -> readonly[T] | None:
    return x


def ro_sync[T](x: readonly[T]) -> bool:
    p = ro_opt(x)  # a const source  # tpyc: ok
    return p is not None


def ro_branch[T](xs: readonly[list[T]], keep: bool) -> bool:
    if keep:
        p: readonly[T] | None = xs[0]  # predeclared const before the branch  # tpyc: ok
    else:
        p = None
    return p is not None


def ro_gen[T](xs: readonly[list[T]]) -> Iterator[bool]:
    p: readonly[T] | None = None
    yield p is None
    if len(xs) > 0:
        p = xs[0]  # a const frame field  # tpyc: ok
    yield p is not None


async def ro_async[T](x: readonly[T]) -> bool:
    p = ro_opt(x)  # a const coroutine frame field  # tpyc: ok
    await asyncio.sleep(0)
    return p is not None


def take_none[T](x: T, o: T | None) -> bool:
    return o is None


def relay[T](x: T) -> bool:
    return take_none(x, None)  # None at a trait parameter, T from x  # tpyc: ok


def ro_default[T](tag: T, x: readonly[T | None] = None) -> bool:
    return x is None


def ro_default2[T](tag: T, x: readonly[T] | None = None) -> bool:
    return x is None


class Maker[T]:
    def empty(self) -> T | None:
        return None  # a zero-argument result at an explicit T

    def take(self, o: T | None) -> bool:
        return o is None


def value_for[T](v: T) -> T | None:
    return v


def const_locals() -> None:
    # const trait locals: plain body, branch predeclaration, frames
    c = C(1)
    print("const sync", ro_sync(3), ro_sync(False), ro_sync(c))
    print("const branch", ro_branch([3], True), ro_branch([3], False),
          ro_branch([False], True), ro_branch([C(1)], True))
    none_c: list[C] = []
    print("const gen", list(ro_gen([3])), list(ro_gen([False])),
          list(ro_gen([C(1)])), list(ro_gen(none_c)))
    print("const async", asyncio.run(ro_async(3)),
          asyncio.run(ro_async(False)), asyncio.run(ro_async(c)))


def none_spellings() -> None:
    # None at a trait parameter (T from another argument, T explicit) and
    # at a readonly default
    c = C(1)
    print("none arg", relay(4), relay(False), relay(c))
    # ... and from a concrete caller: the trait's empty value at the
    # call's template argument, a class payload's null pointer included
    print("none concrete", take_none(4, None), take_none(False, None),
          take_none(c, None))  # tpyc: ok
    print("none explicit", Maker[int32]().take(None), Maker[bool]().take(None),
          Maker[bool]().take(False), Maker[C]().take(None), Maker[C]().take(c))
    e = Maker[int32]().empty()
    eb = Maker[bool]().empty()
    show("none empty", e)
    show("none emptyb", eb)
    print("none default", ro_default(3), ro_default(False), ro_default(True, False),
          ro_default2(3), ro_default2(False), ro_default2(True, False))
    # a trait result rebound to None
    a = value_for(5)
    a = None
    show("none rebind", a)
    b = value_for(False)
    show("none rebindb", b)
    b = None
    show("none rebindbn", b)


def main_const() -> None:
    const_locals()
    none_spellings()
