# What a readonly operand does not change: comparisons, an operator both
# operands' classes answer, and `op=` on a readonly value.
from __future__ import annotations
from tpy import ValueType, int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __lt__(self, o: readonly[A]) -> bool:
        return False

    def __eq__(self, o: readonly[A]) -> bool:
        return self.n == o.n

    def __floordiv__(self, o: readonly[A]) -> int32:
        return 1


class B(A):
    def __gt__(self, o: readonly[A]) -> bool:
        return True

    def __rfloordiv__(self, o: readonly[A]) -> int32:
        return 2


class Money(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __add__(self, k: int32) -> Money:
        return Money(self.n + k)


def compare(a: readonly[A], a2: readonly[A]) -> None:
    print("compare", a < a2, a == a2, a != a2)  # tpyc: ok


def subclass_first(a: readonly[A], b: B) -> None:
    # Python asks the subclass's reflected method first.
    print("subclass compare", a < b)  # tpyc: ok
    print("subclass divide", a // b)  # tpyc: ok


def in_place(k: readonly[int32], m: readonly[Money]) -> None:
    # A value parameter is the function's own: `op=` rebinds it.
    k += 1  # tpyc: ok
    m += 1  # tpyc: ok
    print("in place", k, m.n)


def main() -> None:
    compare(A(1), A(1))
    subclass_first(A(1), B(1))
    in_place(3, Money(4))
