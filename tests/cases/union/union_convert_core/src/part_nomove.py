# A union whose members are @nomove TPy classes at an owning last-use return
# and literal: their C++ move exists, so each alternative moves out as master
# moved it, no copy hook runs, and nothing is refused. An owning argument
# copies, as on master (union_convert_native part_last_use).
from __future__ import annotations
from tpy import int32, Own, nomove


@nomove
class P1:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own[P1]:
        # Every copy doubles the value, so the output counts copies.
        return P1(self.v * 2)


@nomove
class P2:
    def __init__(self, v: int32) -> None:
        self.v = v


class Node:
    def __init__(self, v: int32) -> None:
        self.v = v


def val(u: P1 | P2) -> int32:
    if isinstance(u, P1):
        return u.v
    return u.v


def node_val(u: Node | P2) -> int32:
    if isinstance(u, Node):
        return u.v
    return u.v


def mk(k: int32) -> Own[P1 | P2]:
    u: P1 | P2 = P1(k)
    if k > 100:
        u = P2(k)
    return u  # the owned local's last use: P1 moves out, no __copy__


def lit(k: int32) -> Own[list[P1 | P2]]:
    u: P1 | P2 = P1(k)
    if k > 100:
        u = P2(k)
    return [u]  # moved into the literal's element


def app_mixed(xs: list[Node | P2], k: int32) -> None:
    u: Node | P2 = Node(k)
    if k > 100:
        u = P2(k)
    xs.append(u)  # a @nomove member beside a movable one: copied, as on master


def main() -> None:
    ys = lit(4)
    print("nomove_return", val(mk(3)))
    print("nomove_sinks", val(ys[0]))
    ns: list[Node | P2] = []
    app_mixed(ns, 5)
    print("nomove_mixed", len(ns), node_val(ns[0]))
