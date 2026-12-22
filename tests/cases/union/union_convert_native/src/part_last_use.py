# An owned union local at its last use as an owning argument (`append`) is
# copied whole, as master copies it, where its scalar twin moves (TODO.md
# "A union member behaves as its scalar", the last-use owning-arg entry).
# The copy hooks double the value, so the output counts copies and differs
# from CPython, which hands the object itself on.
from __future__ import annotations
from tpy import int32, Own, nomove


class Dup:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own[Dup]:
        return Dup(self.v * 2)


class Leaf:
    def __init__(self, v: int32) -> None:
        self.v = v


def dup_v(u: Dup | Leaf) -> int32:
    if isinstance(u, Dup):
        return u.v
    return u.v


def append_hook(xs: list[Dup | Leaf], k: int32) -> None:
    u: Dup | Leaf = Dup(k)
    if k > 100:
        u = Leaf(k)
    xs.append(u)  # copied in at its last use, as on master: one __copy__


def append_hook_scalar(xs: list[Dup], k: int32) -> None:
    d = Dup(k)
    xs.append(d)  # the scalar twin moves: no __copy__


@nomove
class P1:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own[P1]:
        return P1(self.v * 2)


@nomove
class P2:
    def __init__(self, v: int32) -> None:
        self.v = v


def p_val(u: P1 | P2) -> int32:
    if isinstance(u, P1):
        return u.v
    return u.v


def append_nomove(xs: list[P1 | P2], u: P1 | P2) -> None:
    # A value sink, not a slot write: a lent @nomove union is copied in.
    xs.append(u)  # tpyc: warning(/copies P1 \| P2 into owned storage/)


def lit_nomove(u: P1 | P2) -> Own[list[P1 | P2]]:
    # The list literal's element: copied.
    return [u]  # tpyc: warning(/copies P1 \| P2 into owned storage/)


def main() -> None:
    hs: list[Dup | Leaf] = []
    append_hook(hs, 3)
    ds: list[Dup] = []
    append_hook_scalar(ds, 3)
    print("last_use_hook", dup_v(hs[0]), ds[0].v)
    ps: list[P1 | P2] = []
    append_nomove(ps, P1(3))
    qs = lit_nomove(P2(4))
    print("sink_nomove", p_val(ps[0]), p_val(qs[0]))
