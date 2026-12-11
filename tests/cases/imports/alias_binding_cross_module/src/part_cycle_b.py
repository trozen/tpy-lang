from __future__ import annotations
from tpy import int32
import part_cycle_a


class Leaf:
    n: int32

    def __init__(self) -> None:
        self.n = 0


type Tree = None | int32 | Leaf | list[Tree]


def use() -> str:
    t: Tree = [2]
    part_cycle_a.grow(t)
    return str(t) + " " + part_cycle_a.tag()
