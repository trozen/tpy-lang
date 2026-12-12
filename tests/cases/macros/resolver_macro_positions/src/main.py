# A resolver site at every part of a generator expression, under `await`,
# under a fill-only slot, at a truth test, as a tuple element, and with an
# operand only its parameter types (a generic method's, a static method's
# or a conditional's result, a nested resolver's answer). The site becomes
# the call the user would write (`atarget(x)`) before any consumer reads
# it, or, where a local shadows the answered name, a call of the caller
# module's function still.
import asyncio

from tpy import Own, int32, int64
from rq import (q_async, q_box, q_dup, q_make, q_named, q_sign, q_target,
                q_total)


def is_pos(x: int32) -> bool:
    return x > 0


def dup_list(x: int32) -> Own[list[int32]]:
    return [x, x * 10]


def count_list(xs: list[int64]) -> int32:
    return len(xs)


def make_list[T]() -> Own[list[T]]:
    xs: list[T] = []
    return xs


class Maker:
    def empty[T](self) -> Own[list[T]]:
        return []

    @staticmethod
    def fresh[T]() -> Own[list[T]]:
        return []

    @classmethod
    def made[T](cls) -> Own[list[T]]:
        return []

    async def total(self, it: list[int32]) -> int32:
        t = 0
        for x in it:
            await asyncio.sleep(0)
            t += x
        return t


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n > 0


def make_box(n: int32) -> Own[Box]:
    return Box(n)


async def atarget(x: int32) -> int32:
    await asyncio.sleep(0)
    return x + 1


async def run_async() -> int32:
    # async: the answered coroutine is awaited as written
    return await q_async(41)  # tpyc: ok


async def run_method(k: int32) -> int32:
    # a method answer awaited over a temporary argument: the frame keeps
    # what the written `await m.total([k] * 3)` keeps
    m = Maker()
    return await q_total(m, [k] * 3)  # tpyc: ok


def neg(x: int32) -> int32:
    return -x


def pos(x: int32) -> int32:
    return x


def target(x: int) -> int:
    return x + 2


def shadowed(target: int) -> int:
    # a parameter `target`: the answer is still the module's function
    return q_target(3) + target  # tpyc: ok


def main() -> None:
    xs = [-1, 2, 3]
    # generator expression: the condition and a later iterable
    print("genexpr condition", sum(x for x in xs if q_named(x)))  # tpyc: ok
    print("genexpr iterable", sum(y for x in [1, 2] for y in q_dup(x)))  # tpyc: ok
    print("await", asyncio.run(run_async()), asyncio.run(run_method(2)))
    res = 0
    # the call the resolver commits takes the fill-only slot of the site
    res = count_list(q_make())  # tpyc: ok
    print("fill slot", res)
    # operands typed by the parameter they land in
    print("generic method operand", q_named(Maker().empty()))  # tpyc: ok
    print("nested resolver operand", q_named(q_make()))  # tpyc: ok
    print("static method operand", q_named(Maker.fresh()))  # tpyc: ok
    print("classmethod operand", q_named(Maker.made()))  # tpyc: ok
    flag = len(xs) > 1
    print("conditional operand",
          q_named(make_list() if flag else make_list()))  # tpyc: ok
    # truth tests of the answered class's `__bool__`
    if q_box(1):  # tpyc: ok
        print("truth if", 1 if q_box(0) else 0)  # tpyc: ok
    print("truth genexpr", sum(x for x in [0, 1, 2] if q_box(x)))  # tpyc: ok
    # a tuple element typed by the declared tuple
    t: tuple[list[int64], int32] = (q_make(), 1)  # tpyc: ok
    print("tuple element", len(t[0]), t[1])
    # a signed literal as resolver metadata
    print("signed metadata", q_sign(-1, 7), q_sign(1, 7))  # tpyc: ok
    print("shadowed answer", shadowed(100))


main()
