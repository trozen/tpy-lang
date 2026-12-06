# A lambda's parameter over record elements of a list parameter not declared
# readonly binds the mutable element (`B&`), whether it reads or writes it.
import asyncio
from typing import Callable
from tpy import int32


class B:
    v: bool
    n: int32

    def __init__(self, v: bool) -> None:
        self.v = v
        self.n = 0

    def __bool__(self) -> bool:
        return self.v

    def bump(self) -> int32:
        self.n += 1
        return self.n


def reads(b: B) -> bool:
    return b.v


def apply(f: Callable[[B], bool], b: B) -> bool:
    return f(b)


def over_param(xs: list[B]) -> None:
    # list() of a filter copies each kept element out (the warnings below)
    # The lambda reads its element only: it takes the list's mutable element.
    print("filter", len(list(filter(lambda v: v.__bool__(), xs))))  # tpyc: warning(/copies B elements/)
    print("map", any(map(lambda v: v.__bool__(), xs)))
    print("call", len(list(filter(lambda v: reads(v), xs))))  # tpyc: warning(/copies B elements/)
    # A nested lambda reading the outer one's parameter.
    print("nested", len(list(filter(lambda v: any(map(lambda w: w.v == v.v, xs)), xs))))  # tpyc: warning(/copies B elements/)


async def in_async(xs: list[B]) -> int32:
    # A coroutine body's reading lambda takes the const list's element too;
    # list() copies the kept elements out (the warning).
    return len(list(filter(lambda v: v.__bool__(), xs)))  # tpyc: warning(/copies B elements/)


def writes_through() -> None:
    xs = [B(False), B(True)]
    # A lambda that writes its element keeps a mutable parameter; list()
    # copies the kept elements out (the warnings).
    print("bump", len(list(filter(lambda v: v.bump() > 0, xs))), xs[0].n)  # tpyc: warning(/copies B elements/)
    # The nested lambda writes the outer parameter through its capture.
    print("nested bump", len(list(filter(lambda v: any(map(lambda w: v.bump() > 5, xs)), xs))), xs[0].n)  # tpyc: warning(/copies B elements/)


def main() -> None:
    xs = [B(False), B(True)]
    over_param(xs)
    print("async", asyncio.run(in_async(xs)))
    writes_through()
    # A Callable slot: the reading lambda binds const, the writing one not.
    print("callable", apply(lambda v: v.v, xs[1]), apply(lambda v: v.bump() > 0, xs[1]), xs[1].n)
