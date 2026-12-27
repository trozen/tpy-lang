# A unary operator on a readonly object whose class only has a mutating method
# for it is refused, as the explicit call is.
from __future__ import annotations
from tpy import int32, readonly


class Meter:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly(False)
    def __neg__(self) -> int32:
        self.n += 1
        return -self.n


def use(m: readonly[Meter]) -> None:
    print(-m)  # tpyc: error(/Cannot call non-readonly method '__neg__' on readonly reference/)


use(Meter(1))
