# `Wrap[Node]` holds `list[tuple[Node, int32] | bool]`, the alias `Expr` at `T = Node`:
# `Expr` is recognized as a recursive union behind the generic class.
from __future__ import annotations

from tpy import int32

import part_acyclic
import part_concrete
import part_generic
import part_nodefault
import part_plain_cycle
from wrap import Wrap


class Node:
    w: Wrap[Node]


type Expr = tuple[Node, int32] | bool


def value(x: Expr) -> bool:
    return isinstance(x, bool)


def main() -> None:
    print("nested arg:", value(False))  # tpyc: ok
    part_concrete.main()
    part_acyclic.main()
    part_generic.main()
    part_nodefault.main()
    part_plain_cycle.main()


main()
