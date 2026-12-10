# Async twins of part_frames_more: each write after an await lands in the
# frame's own storage, or keeps the head rule its plain twin has.
import asyncio
from tpy import int32, readonly
import json
from fixtures import A, Dog, hear, make_opt, show
from frame_fixtures import Calls, make_holder, mk_sub, total
from frame_subclasses import Base, make_gen_sub, make_sub


async def a_concat(a: list[int32]) -> None:
    # straight line: a list concatenation into an Optional list local
    xs: list[int32] | None = [1]
    ys = xs
    await asyncio.sleep(0)
    xs = a + [2]  # tpyc: ok
    if xs is not None:
        xs.append(5)
    print("async concat", -1 if xs is None else len(xs),
          -1 if ys is None else len(ys), len(a))


async def a_for_walrus() -> None:
    # loop: a walrus in the body, its name read after the loop
    for i in range(2):
        await asyncio.sleep(0)
        if (w := make_opt(i + 7)) is not None:  # tpyc: ok
            w.n += 1
    print("async for walrus", show(w))


async def a_sub() -> None:
    # a subclass object a call returns, into the base's Optional local
    x: A | None = A(1)
    y = x
    await asyncio.sleep(0)
    x = mk_sub(3)  # tpyc: warning(/upcast narrows/)
    if x is not None:
        x.n += 10
    print("async sub", show(x), show(y))


async def a_const(h: readonly[A]) -> None:
    # a readonly parameter's alias, then a fresh object into the const field
    x: A | None = h
    await asyncio.sleep(0)
    x = A(5)  # tpyc: ok
    # read in place (BUGS.md#frame-const-field-fresh-rebind-mutable-arg-gpp)
    print("async const", x.n if x is not None else -1, h.n)


async def a_poly() -> None:
    # a subclass of another module, and a generic one, held whole by the field
    x: Base | None = None
    await asyncio.sleep(0)
    x = make_sub(5)  # tpyc: warning(/upcast narrows/)
    if x is not None:
        x.n += 1
        print("async poly module", x.speak())
    x = make_gen_sub(2)
    if x is not None:
        print("async poly generic", x.speak())


async def a_union() -> None:
    # a rebound union local: its field holds the union whole
    v = json.loads("[1]")
    w = v
    await asyncio.sleep(0)
    v = json.loads("[5, 6]")  # tpyc: ok
    if isinstance(v, list):
        v.append(7)
    print("async union", json.dumps(v), json.dumps(w))


async def a_nested_branch_types(c1: bool, c2: bool) -> None:
    # nested arms under the first: the write after the join decides on the
    # type the frame registered, not an inner arm's narrower one
    if c1:
        if c2:
            p = A(1)
            await asyncio.sleep(0)
        else:
            p = A(2)
            await asyncio.sleep(0)
    else:
        p: A | None = None
        await asyncio.sleep(0)
    p = make_holder(5).o  # tpyc: ok
    if p is not None:
        p.n += 1
    print("async nested branch types", show(p))


async def a_nested_branch_walrus(c1: bool, c2: bool) -> None:
    # a walrus after the nested arms writes the frame field the arms bound
    if c1:
        if c2:
            p = A(1)
            await asyncio.sleep(0)
        else:
            p = A(2)
            await asyncio.sleep(0)
    else:
        p: A | None = None
        await asyncio.sleep(0)
    if (p := make_holder(5).o) is not None:  # tpyc: ok
        p.n += 1
    print("async nested branch walrus", show(p))


async def a_join(c: bool) -> None:
    # a walrus binding in one arm, reassigned and tested after the join
    if c:
        await asyncio.sleep(0)
        k = (p := A(5)).n  # tpyc: ok
    else:
        p: A | None = None
        k = 0
        await asyncio.sleep(0)
    p = make_opt(7)
    if p is not None:
        p.n += k
    print("async join", show(p))


async def a_while_hear(calls: Calls) -> None:
    # suspending while head: a temporary argument evaluated once per pass
    x: A | None = A(1)
    k = 3
    while (x := make_opt(hear(Dog(k - calls.tick())))) is not None:  # tpyc: ok
        await asyncio.sleep(0)
        k -= 1
    print("async while hear", show(x), k, calls.n)


async def a_if_varargs() -> None:
    # suspending if head: a varargs walrus, an await in its body
    x: A | None = A(1)
    y = x
    await asyncio.sleep(0)
    if (x := A(total(3, 4))) is not None:  # tpyc: ok
        await asyncio.sleep(0)
        x.n += 1
    print("async if varargs", show(x), show(y))


async def a_scalar_while() -> None:
    # while head: a scalar walrus over a varargs call
    n = 3
    while (n := total(n, -1)) > 0:  # tpyc: ok
        await asyncio.sleep(0)
    print("async scalar while", n)


async def a_first_while() -> None:
    # while head: a rebound pointer local's first binding over a varargs call
    k = 2
    seen = 0
    while (p := A(total(k, 1))).n > 1:  # tpyc: ok
        await asyncio.sleep(0)
        p.n += 10
        seen += p.n
        p = A(1)
        k -= 1
    print("async first while", p.n, seen)


async def a_rebind_while() -> None:
    # while head: the same local reassigned by the walrus over a varargs call
    k = 2
    seen = 0
    p = A(0)
    await asyncio.sleep(0)
    while (p := A(total(k, 1))).n > 1:  # tpyc: ok
        await asyncio.sleep(0)
        p.n += 10
        seen += p.n
        k -= 1
    print("async rebind while", p.n, seen)


async def run_all() -> None:
    await a_concat([1])
    await a_for_walrus()
    await a_sub()
    await a_const(A(2))
    await a_poly()
    await a_union()
    await a_nested_branch_types(True, True)
    await a_nested_branch_types(False, True)
    await a_nested_branch_walrus(True, True)
    await a_nested_branch_walrus(False, True)
    await a_join(True)
    await a_join(False)
    await a_while_hear(Calls())
    await a_if_varargs()
    await a_scalar_while()
    await a_first_while()
    await a_rebind_while()


def main() -> None:
    asyncio.run(run_all())
