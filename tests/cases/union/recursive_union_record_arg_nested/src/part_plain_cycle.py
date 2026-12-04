# Non-generic twin of part_generic.py, with no union alias: `Wrap` (no
# `__init__`) sits in `std::tuple<Wrap, int32_t>` while `Node` is incomplete.
from __future__ import annotations

from tpy import int32


class Wrap:
    xs: list[Node]


class Node:
    t: tuple[Wrap, int32]
    k: int32


def main() -> None:
    w = Wrap()
    w.xs = [Node()]
    n = Node()
    n.k = 3
    n.t = (w, 2)  # read back through the tuple only, so copy vs alias is moot
    print("plain cycle:", len(n.t[0].xs), n.t[1], n.k)  # tpyc: ok
