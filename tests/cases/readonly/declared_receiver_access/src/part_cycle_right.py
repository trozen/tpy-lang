# Import-cycle provider, right half (see `part_cycle_left.py`).
from __future__ import annotations
from typing import Self
from tpy import int32, readonly
import part_cycle_left


class Right:
    m: int32

    def __init__(self, m: int32) -> None:
        self.m = m

    def fill(self: readonly[Self], out: list[int32]) -> None:
        out.append(self.m)


def through_left(lf: readonly[part_cycle_left.Left],
                 out: list[int32]) -> None:
    # The cycle peer's receiver-only method on a readonly receiver.
    lf.fill(out)  # tpyc: ok
