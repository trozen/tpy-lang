# The other half of `part_cycle_a`.
from __future__ import annotations
from typing import Final
from tpy import *
import part_cycle_a


class Second:
    LIMIT: Final[int32] = 5
    n: int32 = 2

    def add(self, o: part_cycle_a.First) -> int32:
        return self.n + o.n


def main() -> None:
    print("cycle", part_cycle_a.of_second())
    print("cycle", part_cycle_a.First().add(Second()) + Second().add(part_cycle_a.First()))
