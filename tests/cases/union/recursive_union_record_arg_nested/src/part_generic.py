# The record without `__init__` inside the tuple is a generic instantiation.
from __future__ import annotations

from tpy import int32


class G[T]:
    xs: list[T]
    k: int32


class Node:
    ts: list[tuple[G[Node], int32]]  # std::tuple<G<Node>, int32_t>


def main() -> None:
    inner = Node()
    inner.ts = []
    g: G[Node] = G()
    g.xs = [inner]
    g.k = 1
    n = Node()
    n.ts = []
    ts = n.ts
    ts.append((g, 2))  # mutated through an alias, observed through n
    print("generic:", len(n.ts), len(n.ts[0][0].xs), n.ts[0][0].k)  # tpyc: ok
