# Async twins of the fresh reassignments: each write after an await
# lands in the frame's own storage and re-points at the object CPython binds.
import asyncio
from tpy import int32, copy
from fixtures import A, Dog, P, hear, make_opt, show
from frame_fixtures import Calls, total


async def a_select(c: bool) -> None:
    # loop: a fresh select after an await, a new object each pass
    x: A | None = A(1)
    y = x
    for i in range(2):
        await asyncio.sleep(0)
        x = A(5 + i) if c else A(0)  # tpyc: ok
        if x is not None:
            x.n += 10
    print("async select", show(x), show(y))


async def a_comp() -> None:
    # straight line: a comprehension into an Optional list local
    xs: list[int32] | None = [1]
    ys = xs
    await asyncio.sleep(0)
    xs = [i * 2 for i in range(3)]  # tpyc: ok
    if xs is not None:
        xs.append(9)
    print("async comp", -1 if xs is None else len(xs), -1 if ys is None else len(ys))


async def a_temps(c: bool) -> None:
    # branch: a constructor and an Own[T | None] call whose argument needs a temporary
    x: A | None = A(1)
    v = make_opt(2)
    w = v
    await asyncio.sleep(0)
    if c:
        x = A(hear(Dog(7)))  # tpyc: ok
        v = make_opt(hear(Dog(8)))  # tpyc: ok
    if v is not None:
        v.n += 100
    print("async temps", show(x), show(v), show(w))


async def a_copy(p: P) -> None:
    # try-finally: copy() into an Optional local, a new object
    x: P | None = P(1)
    try:
        await asyncio.sleep(0)
        x = copy(p)  # tpyc: ok
        if x is not None:
            x.n += 10
    finally:
        print("async copy", -1 if x is None else x.n, p.n)


async def a_list_temps() -> None:
    # rebound list local: a literal whose element needs a temporary
    xs = [1]
    ys = xs
    await asyncio.sleep(0)
    xs = [hear(Dog(7)), 2]  # tpyc: ok
    xs.append(3)
    print("async list temps", len(xs), len(ys))


async def a_walrus_hoisted() -> None:
    # walrus head into a binding the try hoists
    try:
        await asyncio.sleep(0)
        if (p := make_opt(6)) is not None:  # tpyc: ok
            p.n += 1
    finally:
        print("async hoisted finally")
    print("async hoisted", show(p))


async def a_walrus_select(c: bool) -> None:
    # walrus head from a select
    x: A | None = A(1)
    y = x
    await asyncio.sleep(0)
    if (x := (A(2) if c else A(3))) is not None:  # tpyc: ok
        x.n += 10
    print("async walrus select", show(x), show(y))


async def a_walrus_comp() -> None:
    # walrus head from a comprehension
    xs: list[int32] | None = [1]
    ys = xs
    await asyncio.sleep(0)
    if (xs := [i for i in range(4)]) is not None:  # tpyc: ok
        xs.append(7)
    print("async walrus comp", -1 if xs is None else len(xs), -1 if ys is None else len(ys))


async def a_walrus_varargs() -> None:
    # if head: a walrus whose value takes a statement temporary (the varargs tuple)
    x: A | None = A(1)
    y = x
    await asyncio.sleep(0)
    if (x := A(total(3, 4))) is not None:  # tpyc: ok
        x.n += 1
    print("async walrus varargs", show(x), show(y))


async def a_while_head(calls: Calls) -> None:
    # suspending while head: the walrus's argument is evaluated once per pass
    x: A | None = A(1)
    k = 3
    while (x := make_opt(k - calls.tick())) is not None:  # tpyc: ok
        await asyncio.sleep(0)
        k -= 1
    print("async while head", show(x), k, calls.n)


async def run_all() -> None:
    await a_select(True)
    await a_select(False)
    await a_comp()
    await a_temps(True)
    await a_copy(P(4))
    await a_list_temps()
    await a_walrus_hoisted()
    await a_walrus_select(True)
    await a_walrus_comp()
    await a_walrus_varargs()
    await a_while_head(Calls())


def main() -> None:
    asyncio.run(run_all())
