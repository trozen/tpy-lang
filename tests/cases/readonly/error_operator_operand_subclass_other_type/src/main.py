# Python asks a subclass on the right first, whatever its reflected method takes;
# TPy would run A.__add__ (BUGS.md#compare-subclass-reflected-priority).
from __future__ import annotations
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, o: readonly[A]) -> int32:
        return 1


class B(A):
    def __radd__(self, o: int32) -> int32:
        return 2


def use(a: readonly[A], b: readonly[B]) -> None:
    print(a + b)  # tpyc: error(/Invalid operand types for '\+': readonly\[A\] and readonly\[B\]/)


use(A(1), B(2))
