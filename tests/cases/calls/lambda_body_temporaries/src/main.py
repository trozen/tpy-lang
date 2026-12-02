# Temporaries a closure or a comprehension declares inside itself, and the
# heads around them: a lambda body's temporary is built on each call.
import asyncio
from typing import Iterator
from tpy import int32, Fn, Own, Array


def side(tag: str) -> int32:
    print(tag, "side")
    return 0


def total(*xs: int32) -> int32:
    # A *args call: its argument pack is a temporary.
    n = 0
    for x in xs:
        n += x
    return n


# Each helper calls its lambda twice: the temporary is built on each call.
def skip(cb: Fn[[], int32]) -> int32:
    return cb() + cb() + 10


def make_list(cb: Fn[[], int32]) -> Own[list[int32]]:
    return [cb(), cb()]


class Base:
    def __init__(self, b: int32) -> None:
        self.b = b


class Sub(Base):
    v: int32

    def __init__(self, k: int32) -> None:
        # Base initializer: the lambda's held `or` temp stays in the closure.
        super().__init__(skip(lambda: side("ctor") or 5))  # tpyc: ok
        # Field initializer: the lambda's *args pack stays in the closure.
        self.v = skip(lambda: total(k, side("ctor")))  # tpyc: ok


class R:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> 'R':
        print("with enter", self.n)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        print("with exit", self.n)


def make_r(cb: Fn[[], int32]) -> Own[R]:
    return R(cb() + cb())


class Mixed:
    v: int32

    def __init__(self, k: int32) -> None:
        # A lambda temporary in an initializer beside a body statement's own temporary.
        self.v = skip(lambda: total(k, side("mixed")))  # tpyc: ok
        print("mixed body", total(k, side("mixed body")))  # tpyc: ok


def ctor(k: int32) -> None:
    s = Sub(k)
    print("ctor", s.b, s.v)
    m = Mixed(k)
    print("mixed", m.v)


def slice_bound(k: int32) -> None:
    # Annotated: an unannotated literal resolves to Array (BUGS.md#slice-assign-array-demoted-local).
    xs: list[int32] = [10, 20, 30]
    # Slice-assignment bound.
    xs[skip(lambda: total(k, side("slice"))) - 9:] = [99]  # tpyc: ok
    print("slice", len(xs), xs[0], xs[1])


def for_head(k: int32) -> None:
    # A `for` head whose only temporary is in the lambda body.
    for x in make_list(lambda: total(k, side("for"))):  # tpyc: ok
        print("for", x)


def match_subject(k: int32) -> None:
    # A `match` subject whose only temporary is in the lambda body.
    match skip(lambda: side("match") or k):  # tpyc: ok
        case 14:
            print("match fourteen")
        case _:
            print("match other")


def with_head(k: int32) -> None:
    # A `with` head whose only temporary is in the lambda body; the target
    # is the same object after the block.
    with make_r(lambda: side("with") or 5) as t:  # tpyc: ok
        t.n += 1
        print("with body", t.n)
    t.n += 10
    print("with after", t.n)


def fstring_subject(k: int32) -> None:
    # A `match` subject whose only temporary is an f-string interpolation's.
    match f"{side('fstring') or k}":  # tpyc: ok
        case "3":
            print("fstring three")
        case _:
            print("fstring other")


def from_array(xs: Own[Array[int32, 3]]) -> Own[Array[int32, 3]]:
    return xs


def array_source(k: int32) -> None:
    # A `for` source whose only temporary is in an Array comprehension's element.
    for x in from_array([total(i, k) for i in range(3)]):  # tpyc: ok
        print("array", x)


async def tick() -> None:
    await asyncio.sleep(0)


async def async_positions(k: int32) -> int32:
    await tick()
    # A coroutine body: a `match` subject and a slice-assignment bound.
    match skip(lambda: side("async match") or k):  # tpyc: ok
        case 14:
            print("async match fourteen")
        case _:
            print("async match other")
    await tick()
    # Annotated: an unannotated literal resolves to Array (BUGS.md#slice-assign-array-demoted-local).
    xs: list[int32] = [1, 2, 3]
    xs[skip(lambda: total(k, side("async slice"))) - 13:] = [9]  # tpyc: ok
    return len(xs) * 10 + xs[1]


def gen(k: int32) -> Iterator[int32]:
    # A generator body: a `match` subject and a slice-assignment bound.
    match skip(lambda: side("gen match") or k):  # tpyc: ok
        case 14:
            yield 14
        case _:
            yield 0
    # Annotated: an unannotated literal resolves to Array (BUGS.md#slice-assign-array-demoted-local).
    xs: list[int32] = [1, 2, 3]
    xs[skip(lambda: total(k, side("gen slice"))) - 13:] = [9]  # tpyc: ok
    yield len(xs)
    yield xs[1]


def nxt(y: int32) -> int32:
    return y + 1


def while_head(y: int32) -> None:
    # A rebinding walrus beside a lambda whose held `or` temp stays in the closure.
    while (y := nxt(y)) < 4 and skip(lambda: side("while") or 5) > 0:  # tpyc: ok
        print("while body", y)
    print("while after", y)


def main() -> None:
    ctor(3)
    slice_bound(0)
    for_head(4)
    match_subject(2)
    with_head(0)
    for v in gen(2):
        print("gen", v)
    while_head(1)
    fstring_subject(3)
    array_source(1)
    r = asyncio.run(async_positions(2))
    print("async", r)


main()
