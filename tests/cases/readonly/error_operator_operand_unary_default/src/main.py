# A unary method with a defaulted parameter does not answer the operator, on a
# readonly operand as on any other (BUGS.md#operator-dunder-defaulted-param).
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __neg__(self, k: int32 = 1) -> int32:
        return -self.n * k


def f(a: readonly[A]) -> None:
    print(-a)  # tpyc: error(/Invalid operand type for unary '-': readonly\[A\]/)


f(A(1))
