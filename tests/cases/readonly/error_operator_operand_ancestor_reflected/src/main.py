# The right class hides its ancestor's reflected method for the left operand, but
# C++ may still run it (BUGS.md#binop-forward-sema-reflected-friend-cpp).
from __future__ import annotations
from tpy import int32, readonly


class Base:
    n: int32

    def __init__(self) -> None:
        self.n = 0


class Left:
    def __add__(self, other: readonly[Base]) -> int32:
        return 10


class Mid(Base):
    @readonly(False)
    def __radd__(self, other: readonly[Left]) -> int32:
        self.n += 1
        return 20


class Child(Mid):
    def __radd__(self, other: int32) -> int32:
        return 30


def use(a: readonly[Left], b: readonly[Child]) -> None:
    print(a + b)  # tpyc: error(/Invalid operand types for '\+': readonly\[Left\] and readonly\[Child\]/)


use(Left(), Child())
