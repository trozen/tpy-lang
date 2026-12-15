# A plain (not `@readonly`) `@native` method keeps its parameters mutable,
# as its TPy twin does: the tuple slot stays `P*` and the @dynamic adapter
# is lent as a mutable lvalue. A per-parameter `readonly[...]` makes that
# one parameter const, and a readonly receiver alone (`self: readonly[Self]`)
# leaves the parameters mutable.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Self
from tpy import int32, readonly
from tpy.extern import native
from fixtures import P, Shape, Sq


@native
class Plain:
    def __init__(self) -> None: ...

    def tup(self, t: tuple[P, int32]) -> int32: ...

    def dyn(self, d: Shape) -> int32: ...

    def tup_ro(self, t: readonly[tuple[P, int32]]) -> int32: ...

    def tup_self(self: readonly[Self], t: tuple[P, int32]) -> int32: ...


class TwinPlain:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    def tup(self, t: tuple[P, int32]) -> int32:
        t[0].n += 1
        return t[0].n + t[1] + self.k

    def dyn(self, d: Shape) -> int32:
        return d.area() + self.k

    def tup_ro(self, t: readonly[tuple[P, int32]]) -> int32:
        return t[0].n + t[1] + self.k

    def tup_self(self: readonly[Self], t: tuple[P, int32]) -> int32:
        t[0].n += 1
        return t[0].n + t[1] + self.k


def main() -> None:
    p = P(1)
    q = P(1)
    sq = Sq(3)
    h = Plain()
    t = TwinPlain()
    # The subject: a plain method's tuple slot stays `P*`; both write through it.
    print("plain tup:", h.tup((p, 1)), t.tup((q, 1)))  # tpyc: ok
    print("plain tup wrote:", p.n, q.n)
    # The subject: a plain method's adapter is lent mutable, as the twin's.
    print("plain dyn:", h.dyn(Sq(2)), t.dyn(Sq(2)))  # tpyc: ok
    print("plain dyn lvalue:", h.dyn(sq), t.dyn(sq))  # tpyc: ok
    # The subject: a `readonly[...]` parameter's tuple slot is `const P*`.
    print("plain tup_ro:", h.tup_ro((p, 1)), t.tup_ro((p, 1)))  # tpyc: ok
    # The subject: a readonly receiver alone keeps the tuple slot `P*`.
    print("plain tup_self:", h.tup_self((p, 1)), t.tup_self((q, 1)))  # tpyc: ok
    print("plain tup_self wrote:", p.n, q.n)
    p.n = 5
    sq.s = 4
    print("plain tup_ro after:", h.tup_ro((p, 1)), t.tup_ro((p, 1)))
    print("plain dyn after:", h.dyn(sq), t.dyn(sq))
