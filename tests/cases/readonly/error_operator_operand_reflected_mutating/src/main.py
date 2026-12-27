# A readonly right operand whose class only has a mutating reflected method for
# the operator is refused, as the explicit call is.
from __future__ import annotations
from tpy import int32, readonly


class Meter:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly(False)
    def __radd__(self, k: int32) -> int32:
        self.n += 1
        return k + self.n


def use(m: readonly[Meter]) -> None:
    print(1 + m)  # tpyc: error(/Cannot call non-readonly method '__radd__' on readonly reference/)


use(Meter(1))
