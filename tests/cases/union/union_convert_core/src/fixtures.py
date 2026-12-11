# Shared types for union_convert_core: a reference member and a value member.
from tpy import int32, Own


class Node:
    def __init__(self, v: int32) -> None:
        self.v = v


class Holder:
    def __init__(self, u: Node | int32) -> None:
        # The borrowed argument is copied into the field: no copy() spells it.
        self.u = u  # tpyc: warning(/copies/)

    def set(self, x: Node | int32) -> None:
        # A field write from a borrowed parameter copies, as in __init__.
        self.u = x  # tpyc: warning(/copies/)


def show(u: Node | int32) -> int32:
    if isinstance(u, Node):
        return u.v
    return u


def bump(u: Node | int32) -> None:
    if isinstance(u, Node):
        u.v += 1


def peek(u: Node | int32, w: Node) -> int32:
    # Writes through a second alias first: a copied `u` would not see it.
    w.v += 10
    return show(u)


class Leaf:
    def __init__(self, v: int32) -> None:
        self.v = v


def val(u: Node | Leaf) -> int32:
    if isinstance(u, Node):
        return u.v
    return u.v


# A recursive alias, declared apart from the generator whose frame holds it.
type Json = None | bool | int32 | str | list[Json]


# Its generic twin: the same wrapper struct, instantiated per argument.
type MaybeTree[T] = None | T | list[MaybeTree[T]]


def mk(n: int32) -> Own[Json]:
    j: Json = [1, 2]
    if isinstance(j, list):
        if n > 2:
            j.append(3)
    return j


# A value-union alias another module's member spells (`list[Num]`): it
# lives here because declared in the module that reads it, the element
# read is refused (BUGS.md#local-alias-union-member-elem-rejects).
type Num = int32 | float
