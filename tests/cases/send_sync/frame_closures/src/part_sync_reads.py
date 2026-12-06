# A closure that only reads its captured copy is Sync (readonly slot, no
# captured argument, `@pure` reader, scalar by value, reading union compare,
# reading unary dunders).
from __future__ import annotations
from typing import Callable
from tpy import Sync, int32, pure, readonly


class P:
    x: int32

    def __init__(self) -> None:
        self.x = 4


@pure
def look(p: P) -> int32:
    return p.x


class Q:
    x: int32

    def __init__(self, n: int32) -> None:
        self.x = n

    def __lt__(self, other: readonly[Q]) -> bool:
        return self.x < other.x

    def __gt__(self, other: readonly[Q]) -> bool:
        return self.x > other.x

    def __neg__(self) -> int32:
        return -self.x

    def __abs__(self) -> int32:
        return self.x


def order(a: Q | P, b: Q | P) -> bool:
    return a < b


def invoke_bool(f: Sync[Callable[[], bool]]) -> bool:
    return f()


def invoke(f: Sync[Callable[[], int32]]) -> int32:
    return f() + f()


def read_p(p: readonly[P]) -> int32:
    return p.x + 1


def inc(k: int32) -> int32:
    return k + 1


def run(reader: Sync[Callable[[readonly[P]], int32]],
        step: Sync[Callable[[int32], int32]]) -> None:
    p = P()
    # The captured copy goes to a readonly Callable parameter.
    print("sync readonly slot", invoke(lambda: reader(p)))  # tpyc: warning(/copies the object 'p'/) warning(/own copy of 'reader'/)
    print("sync no capture arg", invoke(lambda: step(3)))  # tpyc: ok
    print("sync pure reader", invoke(lambda: look(p)))  # tpyc: warning(/copies the object 'p'/)
    n = p.x
    # The scalar copy goes by value: the callable cannot write it.
    print("sync scalar lambda", invoke(lambda: step(n)))  # tpyc: ok

    def by_value() -> int32:
        return step(n)
    print("sync scalar def", invoke(by_value))  # tpyc: ok
    a = Q(1)
    b = Q(2)
    # Both the forward `__lt__` and the reflected `__gt__` read.
    print("sync union compare", invoke_bool(lambda: order(a, b)))  # tpyc: warning(/copies the object 'a'/) warning(/copies the object 'b'/)
    # A unary dunder and `abs` record their reads on the operand, as `a + b`.
    print("sync unary reader", invoke(lambda: -a + abs(b)))  # tpyc: warning(/copies the object 'a'/) warning(/copies the object 'b'/)


def main() -> None:
    run(read_p, inc)
