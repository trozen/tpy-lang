# Owning sinks of a union: an owned local appended at its last use and
# before a later use, a list and Array repeat of an owned local and of a
# borrowed parameter, and copy() of a union with a bytearray member.
from __future__ import annotations
from tpy import int32, Own, copy, Array
from fixtures import Node, Leaf, show, val


class Dup:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own[Dup]:
        # Every copy doubles the value, so the output counts copies.
        return Dup(self.v * 2)


def dup_v(u: Dup | Leaf) -> int32:
    if isinstance(u, Dup):
        return u.v
    return u.v


def append_last(xs: list[Node | int32], k: int32) -> None:
    u: Node | int32 = Node(k)
    if k > 100:
        u = 0
    # The local's last use copies the union in, as master does; the
    # copy-observable section is union_convert_native's part_last_use.
    xs.append(u)  # an owned local's last use


class Bag:
    items: list[int32]

    def __init__(self, k: int32) -> None:
        self.items = [k]


def bag_len(u: Bag | int32) -> int32:
    if isinstance(u, Bag):
        return len(u.items)
    return u


def append_reuse(xs: list[Bag | int32], k: int32) -> None:
    u: Bag | int32 = Bag(k)
    if k > 100:
        u = 0
    # Not the local's last use: the union is copied in, never moved out of
    # `u`, whose list a move would leave empty.
    xs.append(u)  # tpyc: warning(/copies/)
    if isinstance(u, Bag):
        u.items.append(k)
    print("append_reuse", bag_len(u))


def repeat_param(t: Node | Leaf) -> Own[list[Node | Leaf]]:
    # A borrowed parameter repeated: each slot copies what CPython aliases.
    return [t] * 2  # tpyc: warning(/each place gets its own copy of Leaf \| Node/)


def repeat(t: Node | Leaf) -> Own[list[Node | Leaf]]:
    a = copy(t)
    # The owned local converted into the element: each slot holds its own
    # copy of that one, built from `a`, where CPython puts `a` itself in
    # both; the scalar twin the same.
    return [a] * 2  # tpyc: warning(/each place gets its own copy of Leaf \| Node/)


def hooked(k: int32) -> Own[Dup | Leaf]:
    u: Dup | Leaf = Dup(k)
    if k > 100:
        u = Leaf(k)
    return u


def repeat_hook(k: int32) -> bool:
    u = hooked(k)
    d = Dup(k)
    # Each is its local's last use: the union element copies into each slot
    # as its scalar twin does, never moving out of its one source.
    us = [u] * 2  # tpyc: warning(/each place gets its own copy of Dup \| Leaf/)
    ds = [d] * 2  # tpyc: warning(/each place gets its own copy of Dup;/)
    return dup_v(us[0]) == ds[0].v and dup_v(us[1]) == ds[1].v


def repeat_hook_array(k: int32) -> bool:
    u = hooked(k)
    d = Dup(k)
    au: Array[Dup | Leaf, 2] = [u] * 2  # tpyc: warning(/each place gets its own copy of Dup \| Leaf/)
    ad: Array[Dup, 2] = [d] * 2  # tpyc: warning(/each place gets its own copy of Dup;/)
    return dup_v(au[0]) == ad[0].v and dup_v(au[1]) == ad[1].v


def copy_wide(u: Node | bytearray) -> None:
    a = copy(u)  # copy() of a union with a bytearray member
    if isinstance(a, Node):
        a.v += 1
        print("copy_wide", a.v)
    if isinstance(u, Node):
        print("copy_wide_orig", u.v)


def main() -> None:
    xs: list[Node | int32] = []
    append_last(xs, 8)
    print("append_last", len(xs), show(xs[0]))
    ys = repeat(Node(3))
    print("repeat", len(ys), val(ys[0]), val(ys[1]))
    bs: list[Bag | int32] = []
    append_reuse(bs, 6)
    ps = repeat_param(Leaf(2))
    print("repeat_param", len(ps), val(ps[0]), val(ps[1]))
    copy_wide(Node(5))
    print("repeat_hook", repeat_hook(4), repeat_hook_array(4))
