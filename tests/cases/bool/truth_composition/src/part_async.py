# A truth-tested and/or and an awaited leaf inside resumable bodies and a
# loop head: each evaluation tests its own operands.
import asyncio
from typing import Any, Callable, Iterator
from tpy import Own, ValueType, int32

made: list[int32] = []


class A:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v


def fresh() -> Own[A]:
    # truthy on the first call only
    made.append(len(made))
    return A(len(made) == 1)


async def amk(v: bool) -> Own[A]:
    return A(v)


async def awaited(v: bool) -> int32:
    # an awaited value is tested by its __bool__
    if await amk(v):  # tpyc: ok
        return 1
    return 0


async def async_select(a: A, v: bool) -> bool:
    # a tested select across a suspension
    x = await amk(v)
    return bool(x or a)  # tpyc: ok


def gen_select(a: A, n: int32) -> Iterator[bool]:
    for i in range(n):
        # a tested select in a generator body, once per resume
        yield bool(A(i > 0) or a)  # tpyc: ok


def while_head() -> int32:
    n = 0
    # the head runs again: a fresh operand each evaluation
    while bool(fresh() or False):  # tpyc: ok
        n += 1
    return n


class PropFalse:
    @property
    def __bool__(self) -> Callable[[], bool]:
        return lambda: False


async def amk_prop() -> Own[PropFalse]:
    return PropFalse()


def check_any(a: Any) -> bool:
    return bool(a)


async def boxed_await() -> bool:
    # an awaited value boxed into Any keeps its class's test
    return check_any(await amk_prop())  # tpyc: ok


tests: list[int32] = []


class Once(ValueType):
    def __init__(self) -> None:
        pass

    def __bool__(self) -> bool:
        # truthy on its first test only
        tests.append(1)
        return len(tests) == 1


async def amk_once() -> Once:
    return Once()


async def or_await(a: Once) -> bool:
    # an awaited and/or is a value select tested again: `a`, then the kept
    # `a` (BUGS.md#truth-select-await-retests-left)
    return bool(a or (await amk_once()))  # tpyc: ok


trace: list[int32] = []


class Seq(ValueType):
    tag: int32

    def __init__(self, tag: int32) -> None:
        self.tag = tag

    def __bool__(self) -> bool:
        trace.append(self.tag)
        return False


async def amk_seq(tag: int32) -> Seq:
    trace.append(9)
    return Seq(tag)


async def or_await_resumed(a: Seq) -> bool:
    # a falsy left operand: the await runs, then the right operand's test
    return bool(a or (await amk_seq(2)))  # tpyc: ok


class Num:
    def __init__(self, n: int32) -> None:
        self.n = n


async def yes() -> bool:
    return True


async def narrowed(x: Num | A, flag: bool) -> int32:
    # an awaited ternary beside isinstance: the narrowing reaches the body
    if (await yes() if flag else True) and isinstance(x, Num):  # tpyc: ok
        return x.n
    return 0


def main() -> None:
    print("async boxed await", asyncio.run(boxed_await()))
    print("async or await", asyncio.run(or_await(Once())), len(tests))
    print("async or await resumed", asyncio.run(or_await_resumed(Seq(1))),
          trace)
    print("async awaited", asyncio.run(awaited(True)),
          asyncio.run(awaited(False)))
    f = A(False)
    print("async select", asyncio.run(async_select(f, True)),
          asyncio.run(async_select(f, False)))
    print("gen select", list(gen_select(f, 3)))
    print("while head", while_head(), len(made))
    print("async narrowed", asyncio.run(narrowed(Num(2), True)),
          asyncio.run(narrowed(A(True), True)),
          asyncio.run(narrowed(Num(5), False)))
