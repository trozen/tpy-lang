# `**` on a readonly object stays refused: it does not run `__pow__` for an
# object that is not readonly either (BUGS.md#user-record-pow-renders-std-pow).
from __future__ import annotations
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __pow__(self, k: int32) -> int32:
        return self.n + k


def f(a: readonly[A]) -> None:
    print(a ** 2)  # tpyc: error(/Invalid operand types for '\*\*': readonly\[A\] and int/)


f(A(1))
