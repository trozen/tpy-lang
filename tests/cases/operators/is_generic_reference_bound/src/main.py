# `is` / `is not` on an operand of a type parameter bounded `ReferenceType`
# (or a reference class): the objects' addresses, as at the concrete twin.
from __future__ import annotations

from tpy import Ptr, ReferenceType, int32, take_ptr

import part_forms
import part_positions


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


# free function: two bare `T` operands
def same[T: ReferenceType](a: T, b: T) -> bool:
    return a is b  # tpyc: ok


# free function: `is not` against a `T | None` operand
def differ[T: ReferenceType](a: T, b: T | None) -> bool:
    return a is not b  # tpyc: ok


# free function: two `Ptr[T]` operands
def same_ptr[T: ReferenceType](p: Ptr[T], q: Ptr[T]) -> bool:
    return p is q  # tpyc: ok


# free function: mutate through one operand, observe through the other
def bump_if_same[T: ReferenceType](a: T, b: T, c: A) -> None:
    if a is b:  # tpyc: ok
        c.n += 1


def main() -> None:
    x = A(1)
    y = A(1)
    print("core same:", same(x, x), same(x, y))
    print("core differ:", differ(x, None), differ(x, x), differ(x, y))
    p = take_ptr(x)
    print("core ptr:", same_ptr(p, p))
    bump_if_same(x, x, x)
    bump_if_same(x, y, y)
    print("core mutate:", x.n, y.n)
    part_positions.main()
    part_forms.main()


main()
