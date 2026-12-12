# The import-cycle peer of `part_cycle_a`, its plain stubs taking that
# module's value record.
from __future__ import annotations
from typing import overload
from tpy import int32, readonly, ValueType
import part_cycle_a


class PointB(ValueType):
    def __init__(self, value: int32) -> None:
        self.value = value


@overload
def read(p: part_cycle_a.PointA) -> int32: ...  # tpyc: ok
@overload
def read(p: part_cycle_a.PointA, delta: int32) -> int32: ...
@readonly
def read(p: part_cycle_a.PointA, delta: int32 = 0) -> int32:
    return p.value + delta
