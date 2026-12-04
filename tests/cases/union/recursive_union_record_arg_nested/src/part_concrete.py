# Non-generic twin of main.py: `Node`, a record without `__init__`, sits in
# `std::tuple<Node, int32_t>` inside the recursive union `Expr`.
from __future__ import annotations

from tpy import int32


class WrapNode:
    xs: list[tuple[Node, int32] | bool]


class Node:  # the record inside the tuple: declares `Node() = default;`
    w: WrapNode
    tag: int32


type Expr = tuple[Node, int32] | bool


def value(x: Expr) -> bool:
    return isinstance(x, bool)


def add(w: WrapNode, x: Expr) -> None:
    w.xs.append(x)


def main() -> None:
    root = Node()
    root.w = WrapNode()
    root.w.xs = []
    root.tag = 4
    w = root.w
    w.xs.append(True)  # mutated through an alias, observed through root
    w.xs.append(False)
    child = Node()
    child.w = WrapNode()
    child.w.xs = []
    child.tag = 9
    pair: tuple[Node, int32] = (child, 7)
    add(w, pair)  # the tuple alternative, read back below
    print("concrete tuple:", value(root.w.xs[2]))  # tpyc: ok
    print("concrete:", root.tag, len(root.w.xs), value(root.w.xs[1]))  # tpyc: ok
