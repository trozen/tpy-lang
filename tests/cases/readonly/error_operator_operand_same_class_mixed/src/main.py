# Two objects of one class that only has the reflected method: Python never asks
# it there (TypeError), and TPy does not ask it of a readonly right operand.
from __future__ import annotations
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __rsub__(self, o: readonly[A]) -> int32:
        return o.n - self.n


def use(a: A, b: readonly[A]) -> None:
    print(a - b)  # tpyc: error(/Invalid operand types for '-': A and readonly\[A\]/)


use(A(1), A(2))
