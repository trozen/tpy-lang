# Plain stubs over a `@readonly` implementation, each taking the value
# record of an import-cycle peer: its value-ness is judged once both
# modules registered their declarations.
from __future__ import annotations
from typing import overload
from tpy import int32, readonly, ValueType
import part_cycle_b


class PointA(ValueType):
    def __init__(self, value: int32) -> None:
        self.value = value


@overload
def read(p: part_cycle_b.PointB) -> int32: ...  # tpyc: ok
@overload
def read(p: part_cycle_b.PointB, delta: int32) -> int32: ...
@readonly
def read(p: part_cycle_b.PointB, delta: int32 = 0) -> int32:
    return p.value + delta


def main() -> None:
    a = PointA(2)
    b = part_cycle_b.PointB(8)
    print("value cycle", read(b), part_cycle_b.read(a, 3))
