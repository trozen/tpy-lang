# Declarations through a readonly container's element, a `@property` hop,
# and a list's tuple element inside an `if`.
from __future__ import annotations
from tpy import int32, readonly
from fixtures import P


class W:
    i: P

    def __init__(self, n: int32) -> None:
        self.i = P(n)


class Mid:
    q: P | None

    def __init__(self, n: int32) -> None:
        self.q = P(n)


class Holder:
    m: Mid

    def __init__(self, n: int32) -> None:
        self.m = Mid(n)


class Q:
    h: Holder

    def __init__(self, n: int32) -> None:
        self.h = Holder(n)

    @property
    def hp(self) -> Holder:
        return self.h


def ro_elem_field(d: readonly[dict[str, W]], fb: W) -> None:
    # A field of a readonly dict's element, by subscript and by `get`.
    q = d["a"].i  # tpyc: ok
    r = d.get("a", fb).i  # tpyc: ok
    print("ro_elem_field", q.n, r.n)


def property_hop(p: Q) -> None:
    # A chain through a `@property` hop aliases the stored member.
    q = p.hp.m.q  # tpyc: ok
    if q is not None:
        q.n += 4
    s = p.h.m.q
    if s is not None:
        print("property_hop", s.n)


def property_hop_ro(p: readonly[Q]) -> int32:
    # The same chain off a readonly receiver binds const.
    q = p.hp.m.q  # tpyc: ok
    return 0 if q is None else q.n


def branch_tuple_elem(xs: list[tuple[P, int32]], c: bool) -> None:
    # A record element of a list's tuple element, bound inside an `if`.
    if c:
        p = xs[0][0]  # tpyc: ok
        p.n += 1
    print("branch_tuple_elem", xs[0][0].n)


def main() -> None:
    ro_elem_field({"a": W(1)}, W(9))
    q = Q(1)
    property_hop(q)
    print("property_hop_ro", property_hop_ro(q))
    branch_tuple_elem([(P(1), 1)], True)
