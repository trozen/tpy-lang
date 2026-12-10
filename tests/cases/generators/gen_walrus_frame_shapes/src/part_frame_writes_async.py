# The coroutine twins of part_frame_writes: each write after a suspension
# lands as the generator's does.
import asyncio
from tpy import Fn, int32
from part_frame_writes import A, mko, total


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


def ident(b: B) -> B:
    return b


def bump(b: B) -> None:
    b.n += 1


async def a_fstring_walrus() -> None:
    await asyncio.sleep(0)
    # A walrus inside an f-string binds a frame field as any walrus does.
    s = f"{(p := A(5)).n}"  # tpyc: ok
    await asyncio.sleep(0)
    p.n += 1
    t = f"{(p := A(7)).n}"
    print("async fstring", s, t, p.n)


async def a_dead_write(k: int32) -> None:
    await asyncio.sleep(0)
    print("async dead", k)
    return
    # Never runs: the frame holds no slot for the write.
    try:
        if (m := mko(k)) is not None:
            await asyncio.sleep(0)
            print("async dead", m.n)
    finally:
        pass


async def a_dead_after_jumps(k: int32) -> None:
    m = mko(1)
    for i in range(3):
        await asyncio.sleep(0)
        print("async dead jumps", i)
        if i == 0:
            continue
            # Never runs, after a `continue`: no slot.
            m = mko(k)
        if i == 1:
            break
            m = mko(k + 1)
    try:
        raise ValueError("stop")
        m = mko(k + 2)
    except ValueError:
        await asyncio.sleep(0)
        print("async dead jumps", 9)
    if m is not None:
        print("async dead jumps", m.n)


async def a_try_else_dead(k: int32) -> None:
    await asyncio.sleep(0)
    print("async try else dead", k)
    try:
        await asyncio.sleep(0)
        print("async try else dead", 2)
        return
    except ValueError:
        pass
    else:
        # Never runs: the try body always returns.
        # It still holds an unused slot (BUGS.md#frame-dead-write-slot).
        try:
            if (p := mko(12)) is not None:  # tpyc: ok
                await asyncio.sleep(0)
                print("async try else dead", p.n)
        finally:
            pass


async def get[T](a: T) -> T:
    await asyncio.sleep(0)
    return a


async def a_await_rebind[T](fn: Fn[[T], T], pr: Fn[[T], None], a: T,
                            b: T) -> None:
    y = fn(a)
    pr(y)
    # The await's resume binds the frame local reassigned here.
    y = await get(b)  # tpyc: ok
    pr(y)


async def a_hoisted_select(a: A | None, b: A | None, c: bool) -> None:
    try:
        await asyncio.sleep(0)
        # The try hoists `p`; the walrus binds a borrowed parameter.
        if (p := a if c else b) is not None:  # tpyc: ok
            print("async hoisted", p.n)
    finally:
        pass
    if p is not None:
        print("async hoisted after", p.n)


async def a_hoisted_select_write(a: A | None, b: A | None, c: bool) -> None:
    try:
        await asyncio.sleep(0)
        # As above, writing through the alias into the caller's object.
        if (p := a if c else b) is not None:  # tpyc: ok
            p.n += 10
            print("async hoisted write", p.n)
    finally:
        pass
    if p is not None:
        p.n += 100
        print("async hoisted write after", p.n)


async def a_while_head_temp(calls: A) -> None:
    x: A | None = A(1)
    y = x
    passes = 0
    await asyncio.sleep(0)
    # The walrus value's varargs call takes a temporary rebuilt each pass.
    while (x := A(total(calls.tick(), 10))) is not None:  # tpyc: ok
        x.n += 1
        await asyncio.sleep(0)
        print("async while temp", x.n)
        passes += 1
        if passes == 3:
            break
    if y is not None:
        print("async while temp alias", y.n)


async def a_nested_walrus(k: int32) -> None:
    p: A | None = A(1)
    q: A | None = A(2)
    a = p
    b = q
    await asyncio.sleep(0)
    # The inner walrus's write is reached through the outer's value too.
    if (p := A((q := A(k)).n)).n > 0:  # tpyc: ok
        p.n += 1
        await asyncio.sleep(0)
        print("async nested walrus", p.n, q.n)
    if a is not None and b is not None:
        print("async nested walrus old", a.n, b.n)


async def run_all() -> None:
    await a_fstring_walrus()
    await a_dead_write(2)
    await a_dead_after_jumps(4)
    await a_try_else_dead(1)
    a = A(5)
    await a_hoisted_select(a, None, True)
    await a_hoisted_select(a, None, False)
    b = A(7)
    await a_hoisted_select_write(a, b, True)
    await a_hoisted_select_write(a, b, False)
    print("async hoisted write caller", a.n, b.n)
    await a_while_head_temp(A(0))
    await a_nested_walrus(9)


def main() -> None:
    asyncio.run(run_all())
    x = B(10)
    y = B(20)
    # Run on its own: a generic coroutine awaited from another coroutine
    # loses its template arguments in the awaiter's frame
    # (BUGS.md#generic-subcoroutine-frame-targs).
    asyncio.run(a_await_rebind(ident, bump, x, y))
    print("async await rebind", x.n, y.n)
