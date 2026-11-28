# Import-cycle provider, left half: its `self: readonly[Self]` method runs on
# a readonly receiver in the peer that imports it back.
from __future__ import annotations
from typing import Self
from tpy import int32, readonly
import part_cycle_right


class Left:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def fill(self: readonly[Self], out: list[int32]) -> None:
        out.append(self.n)


def through_right(r: readonly[part_cycle_right.Right],
                  out: list[int32]) -> None:
    # The cycle peer's receiver-only method on a readonly receiver.
    r.fill(out)  # tpyc: ok
