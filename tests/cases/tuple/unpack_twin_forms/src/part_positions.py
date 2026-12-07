# Unpack targets at further positions: a tuple parameter, a target already
# in scope, a closure, a comprehension, a generator and an async body.
import asyncio
from typing import Iterator
from tpy import int32
from fixtures import P


# a borrow-form tuple parameter: the target points at the caller's element
def param_rebind(t: tuple[P, int32], q: P) -> None:  # tpyc: mir(certified)
    p, n = t  # tpyc: ok mir_borrows(p, t[0])
    p.x += 10  # writes t[0]
    p = q  # tpyc: ok mir_borrows(p, q) -- re-points p
    p.x += 100  # writes q
    print("pos_param", t[0].x, q.x, n)


# a pointer target already in scope: the unpack re-points it at t[0]
def in_scope_target() -> None:  # tpyc: mir(certified)
    q = P(2)
    t = (P(1), 5)
    p = q
    p, n = t  # tpyc: ok mir_borrows(p, t[0])
    p.x += 10  # writes t[0], not q
    print("pos_in_scope", t[0].x, q.x, n)


# a closure: the unpack in a nested def over captured names
def closure_unpack() -> None:
    t = (P(1), 5)
    q = P(2)

    def inner() -> None:
        p, n = t  # tpyc: ok
        p.x += 10  # writes t[0]
        p = q  # tpyc: ok
        p.x += 100  # writes q
        print("pos_closure", p.x, n)

    inner()
    print("pos_closure", t[0].x, q.x)


def bump(p: P, n: int) -> int:
    p.x += n
    return p.x


# a comprehension: the for-target unpack binds each element in place
def comprehension_unpack() -> None:
    xs = [(P(1), 1), (P(2), 2)]
    got = [bump(p, n) for p, n in xs]  # tpyc: ok
    print("pos_comp", got, xs[0][0].x, xs[1][0].x)


# an async body: the target points at the element across an await
async def async_unpack(t: tuple[P, int32]) -> None:
    p, n = t  # tpyc: ok
    await asyncio.sleep(0)
    p.x += 10  # writes t[0]
    print("pos_async", t[0].x, n)


# an async body: the target is rebound to a frame local after an await,
# as its scalar twin `p = t[0]` is
async def async_rebind(t: tuple[P, int32]) -> int:
    p, n = t  # tpyc: ok
    p.x += 10  # writes t[0]
    await asyncio.sleep(0)
    c = P(30)
    p = c  # tpyc: ok
    p.x += 1  # writes c, not t[0]
    print("pos_async_rebind", t[0].x, c.x, p.x, n)
    return p.x


# a generator body: the target bound before a yield writes the element
# after it (a rebind of it in a generator is refused, as its scalar twin's)
def gen_unpack(t: tuple[P, int32]) -> Iterator[int32]:
    p, n = t  # tpyc: ok
    yield n
    p.x += 10  # writes t[0]
    yield p.x


# an in-scope target re-pointed from a borrow-tuple parameter's element
def param_in_scope(t: tuple[P, int32], q: P) -> None:  # tpyc: mir(certified)
    p = q
    p, n = t  # tpyc: ok mir_borrows(p, t[0])
    p.x += 10  # writes t[0], not q
    print("pos_param_in_scope", t[0].x, q.x, p.x, n)


def main() -> None:
    param_rebind((P(1), 5), P(2))
    in_scope_target()
    closure_unpack()
    comprehension_unpack()
    asyncio.run(async_unpack((P(1), 5)))
    got = asyncio.run(async_rebind((P(7), 2)))
    print("pos_async_rebind", got)
    t = (P(1), 5)
    yielded = [v for v in gen_unpack(t)]
    print("pos_gen", yielded, t[0].x)
    param_in_scope((P(1), 5), P(2))
