# Generator / async frame locals are built with the frame, so a noisy value
# type's `__init__` runs an extra time when the frame is created, with no
# warning (BUGS.md#frame-local-default-init-runs-user-init).
from typing import Iterator
import asyncio
from tpy import ValueType, int32
from fixtures import Noisy


class Wrap[T: ValueType](ValueType):
    x: T

    def __init__(self, x: T) -> None:
        self.x = x


def gen_local() -> Iterator[int32]:  # tpyc: ok
    # generator local: `noisy init 0` at the generator's call.
    n = Noisy(2)
    yield n.v
    n = Noisy(3)
    yield n.v


def gen_copy() -> Iterator[int32]:  # tpyc: ok
    # `m = n` copies the value; m and n stay apart.
    n = Noisy(5)
    m = n
    yield m.v
    n = Noisy(6)
    yield m.v
    yield n.v


def gen_loop(xs: list[Noisy]) -> Iterator[int32]:  # tpyc: ok
    # loop variable over a list of noisy values.
    for x in xs:
        yield x.v


def gen_tuple_loop(ps: list[tuple[Noisy, int32]]) -> Iterator[int32]:  # tpyc: ok
    # tuple-unpacking loop over noisy values.
    for a, b in ps:
        yield a.v + b


def gen_tuple() -> Iterator[int32]:  # tpyc: ok
    # storage tuple holding a noisy value.
    t = (Noisy(2), 5)  # tpyc: type(/tuple\[Noisy, int32\]/)
    yield t[0].v
    yield t[1]


def gen_wrap[T: ValueType](a: T) -> Iterator[int32]:  # tpyc: ok
    # generic generator holding `Wrap[T]`, run at `T = Noisy`.
    w = Wrap[T](a)
    yield 1


class Wrap2(ValueType):
    n: Noisy

    def __init__(self, n: Noisy) -> None:
        self.n = n


def gen_match(w: Wrap2) -> Iterator[int32]:  # tpyc: ok
    # match captures held in the frame.
    match w:
        case Wrap2(n=Noisy(v=xv) as n):
            yield n.v + xv
        case _:
            pass


async def make(v: int32) -> Noisy:
    return Noisy(v)


async def co() -> int32:  # tpyc: ok
    # async local bound from an await.
    n = await make(8)
    await asyncio.sleep(0)
    return n.v


def main() -> None:
    for v in gen_local():
        print("gen_local", v)
    for v in gen_copy():
        print("gen_copy", v)
    xs = [Noisy(10), Noisy(11)]
    for v in gen_loop(xs):
        print("gen_loop", v)
    ps = [(Noisy(12), 1)]
    for v in gen_tuple_loop(ps):
        print("gen_tuple_loop", v)
    for v in gen_tuple():
        print("gen_tuple", v)
    w = Noisy(14)
    for v in gen_wrap(w):
        print("gen_wrap", v)
    # Each result bound first: print writes an earlier argument before a
    # later one runs (BUGS.md#print-args-interleave-output).
    r = asyncio.run(co())
    print("async", r)
    m = Wrap2(Noisy(15))
    rs = list(gen_match(m))
    print("gen_match", rs)
