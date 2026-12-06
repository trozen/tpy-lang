# A closure's write record holds only its own captures: a shadowing inner
# parameter and a reading union compare write none of them.
from __future__ import annotations
from typing import Callable
from tpy import Fn, Sync, int32, readonly


class P:
    x: int32

    def __init__(self) -> None:
        self.x = 0

    def bump(self) -> int32:
        self.x += 1
        return self.x


class R:
    x: int32

    def __init__(self, n: int32) -> None:
        self.x = n

    def __lt__(self, other: readonly[R]) -> bool:
        return self.x < other.x


class S:
    x: int32

    def __init__(self, n: int32) -> None:
        self.x = n


def use(f: Fn[[P], int32]) -> int32:
    return f(P())


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f()


def invoke_b(f: Sync[Callable[[], bool]]) -> bool:
    return f()


def order(a: R | S, b: R | S) -> bool:
    return a < b


def main() -> None:
    p = P()
    # The inner lambda's `p` is its own parameter, not the captured copy.
    print("shadow lambda", invoke(lambda: p.x + use(lambda p: p.bump())))  # tpyc: warning(/copies the object 'p'/)

    def outer() -> int32:  # tpyc: warning(/Escaping closure 'outer' copies local 'p'/)
        return p.x + use(lambda p: p.bump())
    print("shadow def", invoke(outer))  # tpyc: ok
    r = R(1)
    q = R(2)
    # R.__lt__ writes neither operand of the union compare.
    print("order lambda", invoke_b(lambda: order(r, q)))  # tpyc: warning(/copies the object 'r'/) warning(/copies the object 'q'/)

    def by_order() -> bool:  # tpyc: warning(/Escaping closure 'by_order' copies local 'r'/)
        return order(r, q)
    print("order def", invoke_b(by_order))  # tpyc: ok
    p.bump()
    print("after", p.x, r.x)
