# Where both classes answer, C++ may run the other class's method, so readonly
# operands stay refused (BUGS.md#binop-forward-sema-reflected-friend-cpp).
from __future__ import annotations
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, o: readonly[A]) -> int32:
        return self.n + o.n


class B(A):
    def __radd__(self, o: readonly[A]) -> int32:
        return o.n - self.n


def f(a: readonly[A], b: readonly[B]) -> None:
    print(a + b)  # tpyc: error(/Invalid operand types for '\+': readonly\[A\] and readonly\[B\]/)


f(A(1), B(2))
