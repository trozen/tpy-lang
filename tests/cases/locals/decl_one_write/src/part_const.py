# A place stepped off a call or a select is const when that root is.
from __future__ import annotations
from tpy import int32, auto_readonly, readonly
from fixtures import A


class Node:
    a: A

    def __init__(self, n: int32) -> None:
        self.a = A(n)

    @auto_readonly
    def pick(self, m: Node, c: bool) -> int32:
        # The select's field, in both clones.
        x = (m if c else self).a  # tpyc: ok
        return x.n

    def bump(self, m: Node, c: bool) -> None:
        # The mutable twin writes through the same binding.
        x = (m if c else self).a
        x.n += 100


def view(n: Node) -> readonly[Node]:
    return n


def free_call_field(n: Node) -> int32:
    # A field off a free call returning `readonly[Node]`.
    y = view(n).a  # tpyc: ok
    n.a.n += 5
    return y.n


def ro_pick(n: readonly[Node], m: Node, c: bool) -> int32:
    # The const clone of `pick`.
    return n.pick(m, c)


def main() -> None:
    h = Node(1)
    g = Node(2)
    print("const_select", ro_pick(h, g, True), ro_pick(h, g, False))
    h.bump(g, False)
    print("const_select_mut", h.pick(g, False), h.a.n)
    print("const_free_call", free_call_field(h))
