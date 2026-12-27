# Two objects of one class that defines only the reflected method: Python never
# asks it there (TypeError), so readonly operands stay refused.
from __future__ import annotations
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __rsub__(self, o: readonly[A]) -> int32:
        return o.n - self.n


def f(a: readonly[A], b: readonly[A]) -> None:
    print(a - b)  # tpyc: error(/Invalid operand types for '-': readonly\[A\] and readonly\[A\]/)


f(A(1), A(2))
