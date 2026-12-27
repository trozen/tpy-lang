# Python calls the left class's method whatever it declares to take, so running
# the right class's reflected method would be a different program.
from __future__ import annotations
from tpy import int32, readonly


class Scale:
    def __mul__(self, k: int32) -> int32:
        return 1


class Weight:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __rmul__(self, s: readonly[Scale]) -> int32:
        return 3


def use(s: readonly[Scale], w: readonly[Weight]) -> None:
    print(s * w)  # tpyc: error(/Invalid operand types for '\*': readonly\[Scale\] and readonly\[Weight\]/)


use(Scale(), Weight(1))
