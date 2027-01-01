# Two modules that import each other. The header of this one cannot include the other's, so the
# constant is no C++ default here; the call names it all the same.
from __future__ import annotations
from tpy import *
import part_cycle_b


class First:
    n: int32 = 1

    def add(self, o: part_cycle_b.Second) -> int32:
        return self.n + o.n


def of_second(n: int32 = part_cycle_b.Second.LIMIT) -> int32:
    return n
