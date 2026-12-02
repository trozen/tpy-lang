# While heads with a walrus beside a temporary that is not the head's own
# (a comprehension body, a banked held operand) keep compiling, in every arm.
import asyncio
from typing import Iterator
from tpy import int32, Own, error_return, ReturnException


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


class E(Exception, ReturnException):
    pass


@error_return(E)
def er(n: int32) -> int32:
    print("er", n)
    if n < 0:
        raise E()
    return n


def total(*xs: int32) -> int32:
    # A *args call: its argument pack is a statement temporary.
    n = 0
    for x in xs:
        n += x
    return n


def make_list(n: int32) -> Own[list[int32]]:
    return [n]


def mk(n: int32) -> str:
    print("mk", n)
    return "mk-heap-string-0123456789abcdef" * n


@error_return(E)
def comp_source(g: bool, k: int32) -> int32:
    # Plain arm: the comprehension's source temp stays in its block.
    while g and len([((a := x) or 5) for x in make_list(er(k) or 1)]) > 0:  # tpyc: ok
        return k
    return 0


def comp_narrow(u: A | B, k: int32) -> None:
    # Narrowing arm: the same, beside a first-binding walrus.
    while isinstance(u, A) and (y := k) > 0 and len([x for x in make_list(total(k, -1))]) > 0:  # tpyc: ok
        print("comp narrow", k)
        k -= 1
    print("comp narrow after", k)


def banked_rebind(g: bool, n: int32) -> None:
    s = "prior"
    # A rebinding walrus in a held `or` operand behind a guard.
    while g and len((s := mk(n)) or "zz") > 31:  # tpyc: ok
        n -= 1
    print("banked after", n, len(s))


def or_chain(u: A | B, k: int32) -> None:
    # Or-chain narrowing arm: the comprehension's temps beside a first-binding walrus.
    while isinstance(u, B) or ((y := k) > 0 and len([x for x in make_list(total(k, -1))]) > 0):  # tpyc: ok
        print("or chain", k)
        k -= 1
    print("or chain after", k)


def gen_held(u: int32 | str, n: int32) -> Iterator[int32]:
    # Generator: a first-binding walrus in a held `or` operand; the body yields.
    while not isinstance(u, str) or len((s := mk(n)) or "zz") > 31:  # tpyc: ok
        yield n
        n -= 1
    print("gen after", n)


async def tick(n: int32) -> int32:
    return n


async def async_held(u: int32 | str, n: int32) -> int32:
    # Coroutine: the same head; the body awaits.
    while not isinstance(u, str) or len((s := mk(n)) or "zz") > 31:  # tpyc: ok
        n = await tick(n - 1)
        print("async body", n)
    return n


def main() -> None:
    try:
        skipped = comp_source(False, -1)
        ran = comp_source(True, 2)
        print("comp source", skipped, ran)
    except E:
        print("comp source E")
    comp_narrow(A(1), 2)
    banked_rebind(False, 2)
    banked_rebind(True, 2)
    or_chain(A(1), 2)
    for v in gen_held("x", 2):
        print("gen", v)
    r = asyncio.run(async_held("x", 2))
    print("async after", r)


main()
