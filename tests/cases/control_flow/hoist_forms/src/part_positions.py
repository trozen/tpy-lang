# The hoist forms at every position a body can declare one ahead: a
# method, a constructor, a closure body, a `with` body, a try/finally, a
# match arm, an @error_return body, a generator (its frame fields), and an
# async body.
import asyncio
from typing import Iterator
from tpy import int32, error_return, Own, ReturnException
from fixtures import AH, CM, LendCM, P, make_pair


class Bad(Exception, ReturnException):
    pass


class H:
    def __init__(self, k: int32) -> None:
        self.k = k

    def run(self, c: bool) -> int32:
        # method: the first fill of each arm's slot reads `self`
        if c:
            z = AH(self.k)  # tpyc: ok
        else:
            z = AH(self.k + 1)
        return z.a.load()


class K:
    n: int32

    def __init__(self, c: bool) -> None:
        # constructor: a record holding an Atomic, one slot per arm
        if c:
            x = AH(1)  # tpyc: ok
        else:
            x = AH(2)
        keep = x
        x.a.store(x.a.load() + 40)
        self.n = keep.a.load()


def closure_body(c: bool) -> None:
    def inner(k: int32) -> None:
        # closure body: a record holding an Atomic, one slot per arm
        if c:
            z = AH(k)  # tpyc: ok
        else:
            z = AH(k + 1)
        keep = z
        z.a.store(z.a.load() + 1)
        print("closure", keep.a.load())
    inner(10)


def with_body(c: bool) -> None:
    with LendCM(4) as p:
        # with body: a record holding an Atomic built from the target
        if c:
            z = AH(p.v)  # tpyc: ok
        else:
            z = AH(p.v + 1)
        p.v += 100
        print("with body", z.a.load(), p.v)


def try_finally(c: bool) -> None:
    try:
        # try/finally: a record holding an Atomic, in each arm's slot
        if c:
            z = AH(6)  # tpyc: ok
        else:
            z = AH(7)
        z.a.store(z.a.load() + 1)
    finally:
        print("try finally done")
    print("try finally", z.a.load())


def match_arm(k: int32, c: bool) -> None:
    match k:
        case 1:
            # match arm: the unpack targets own their elements per arm
            if c:
                a, b = make_pair(8)  # tpyc: ok
            else:
                a, b = make_pair(9)
            keep = a
            a.v += 1
            print("match arm", keep.v, b.v)
        case _:
            print("match arm other")


@error_return(Bad)
def er_body(c: bool) -> int32:
    # @error_return body: a record holding an Atomic, in each arm
    if c:
        z = AH(11)  # tpyc: ok
    else:
        z = AH(12)
    if z.a.load() > 100:
        raise Bad
    return z.a.load()


def gen_rows(c: bool) -> Iterator[int32]:
    # generator: a record holding an Atomic, in arms and in a loop
    if c:
        x = AH(1)  # tpyc: ok
    else:
        x = AH(2)
    yield x.a.load()
    for i in range(2):
        y = AH(i + 20)
        yield y.a.load()
    # an owned unpack target, rebound, and an owning `with` target
    a, b = make_pair(30)
    a, b = make_pair(a.v + 2)
    yield a.v
    with CM(40) as p:
        p.v += 1
    yield p.v


class HeadCM:
    v: int32

    def __init__(self, p: P) -> None:
        self.v = p.v

    def __enter__(self) -> Own[P]:
        return P(self.v)

    def __exit__(self, et, ev, tb) -> None:
        pass


def gen_head_scope() -> Iterator[int32]:
    # generator: an owning `with` target under the scope its manager's
    # temporary opens keeps its frame field, read after the block
    with HeadCM(P(7)) as x:  # tpyc: ok
        x.v += 1
    yield x.v


def gen_head_rebind() -> Iterator[int32]:
    # generator: the same target rebinding a local an alias still holds
    # lands the entered object in a frame field the pointer aims at
    x = P(3)
    old = x
    with HeadCM(P(7)) as x:  # tpyc: ok
        x.v += 1
    yield x.v
    yield old.v


class ACM:
    def __init__(self, v: int32) -> None:
        self.v = v

    async def __aenter__(self) -> Own[P]:
        await asyncio.sleep(0)
        return P(self.v)

    async def __aexit__(self, et: None, ev: None, tb: None) -> None:
        print("aexit", self.v)


async def async_with(c: bool) -> None:
    # async body: an `async with` target bound to an owned `__aenter__`
    # result stays the frame's (no taken-over object)
    async with ACM(3 if c else 4) as x:  # tpyc: ok
        x.v += 1
        print("async with", x.v)
    print("async with after", x.v)


class HeadACM:
    v: int32

    def __init__(self, p: P) -> None:
        self.v = p.v

    async def __aenter__(self) -> Own[P]:
        await asyncio.sleep(0)
        return P(self.v)

    async def __aexit__(self, et: None, ev: None, tb: None) -> None:
        print("head aexit", self.v)


async def async_head_scope() -> None:
    # async body: an owned `__aenter__` result under the scope its
    # manager's temporary opens, read after the block
    async with HeadACM(P(3)) as x:  # tpyc: ok
        x.v += 1
    print("async head scope", x.v)


def main(c: bool) -> None:
    print("method", H(1).run(c))
    print("ctor", K(c).n)
    closure_body(c)
    with_body(c)
    try_finally(c)
    match_arm(1, c)
    try:
        print("error_return", er_body(c))
    except Bad:
        print("error_return bad")
    for v in gen_rows(c):
        print("gen", v)
    for v in gen_head_scope():
        print("gen head scope", v)
    for v in gen_head_rebind():
        print("gen head rebind", v)
    asyncio.run(async_with(c))
    asyncio.run(async_head_scope())
