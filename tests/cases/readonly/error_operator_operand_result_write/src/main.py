# A result the operator borrows from a readonly object is readonly too.
from __future__ import annotations
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __neg__(self) -> A:
        return self


def f(a: readonly[A]) -> None:
    b = -a
    b.n = 9  # tpyc: error(/Cannot mutate readonly reference .'__neg__' returns it readonly/)


f(A(1))
