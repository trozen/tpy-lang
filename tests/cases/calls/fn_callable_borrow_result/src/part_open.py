# fn_callable_borrow_result: open results (a tuple holding `T`, a bare `U`
# fed a lambda) and a borrowed result held across an await.
import asyncio
from typing import Callable
from tpy import Fn, int32
from fixtures import Rec, pick, tag


def first[T](f: Fn[[T], tuple[T, int32]], x: T) -> T:
    r, k = f(x)
    return r


def apply_bare[T, U](f: Fn[[T], U], x: T) -> U:
    return f(x)


async def tick() -> None:
    await asyncio.sleep(0)


async def bump_async(f: Callable[[Rec], Rec | None], a: Rec) -> int32:
    r = f(a)
    await tick()
    if r is not None:
        r.n += 5
    return a.n


# open tuple: `Fn[[T], tuple[T, int32]]` at T = Rec borrows its element.
def sec_open_tuple() -> None:
    a = Rec(1)
    r = first(tag, a)  # tpyc: ok
    r.n += 10
    print("open tuple:", a.n)


# bare `U` fed a lambda: `val_or_ref_t<U>` holds storage, so the lambda's
# `Rec | None` is copied, which the warning says; read only here.
def sec_bare_lambda() -> None:
    a = Rec(4)
    r = apply_bare(lambda q: pick(q), a)  # tpyc: warning(/copies Rec \| None into owned storage/)
    if r is not None:
        print("bare lambda:", r.n)


# async body: the borrowed result lives across an await.
def sec_async() -> None:
    a = Rec(1)
    print("async:", asyncio.run(bump_async(pick, a)), a.n)


def main() -> None:
    sec_open_tuple()
    sec_bare_lambda()
    sec_async()
