# Writing through an operator result declared `-> readonly[A]` is refused, the
# operand itself being readonly too.
from __future__ import annotations
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __neg__(self) -> readonly[A]:
        return self


def f(a: readonly[A]) -> None:
    b = -a
    b.n = 9  # tpyc: error(/Cannot mutate readonly reference/)


f(A(1))
