# `+` on a readonly list stays refused: the concatenation moves the elements out
# of a temporary operand (BUGS.md#list-concat-moves-readonly-operand).
from __future__ import annotations
from tpy import Own, int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def make() -> Own[readonly[list[A]]]:
    return [A(1)]


def use(b: list[A]) -> None:
    c = make() + b  # tpyc: error(/Invalid operand types for '\+': readonly\[list\[A\]\] and list\[A\]/)
    # The mutable result would hold the readonly list's own object.
    c[0].n = 5


use([A(2)])
