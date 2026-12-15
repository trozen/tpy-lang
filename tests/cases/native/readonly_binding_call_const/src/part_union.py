# A `@readonly` `@native` method's borrow-form union parameter deep-consts
# its pointees (`::tpy::Union<const P*, const Q*>`), as its TPy twin's does;
# a plain one's stay mutable (`::tpy::Union<P*, Q*>`). A union parameter
# passed on converts to each callee's form.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32, readonly
from tpy.extern import native
from fixtures import P, Q


@native
class UHolder:
    def __init__(self) -> None: ...

    @readonly
    def pick(self, u: P | Q) -> int32: ...


class TwinUHolder:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    @readonly
    def pick(self, u: P | Q) -> int32:
        if isinstance(u, P):
            return u.n + self.k
        return u.n * 10 + self.k

    def pick_mut(self, u: P | Q) -> int32:
        if isinstance(u, P):
            u.n += 1
            return u.n + self.k
        u.n += 2
        return u.n * 10 + self.k


# A plain `@native` method writes through the alternative it is handed.
@native
class UPlain:
    def __init__(self) -> None: ...

    def pick_mut(self, u: P | Q) -> int32: ...


def via(u: P | Q) -> None:
    h = UHolder()
    t = TwinUHolder()
    m = UPlain()
    # The subject: a mutable union parameter passed on to a `@readonly`
    # binding is converted to `Union<const P*, const Q*>`, and to a plain one
    # as is. Both mutable calls write the one object `u`.
    print("via ro:", h.pick(u), t.pick(u))  # tpyc: ok
    print("via mut:", m.pick_mut(u), t.pick_mut(u))  # tpyc: ok


def main() -> None:
    p = P(2)
    q = Q(3)
    h = UHolder()
    t = TwinUHolder()
    # The subject: the union argument is lent as `Union<const P*, const Q*>`.
    print("union p:", h.pick(p), t.pick(p))  # tpyc: ok
    print("union q:", h.pick(q), t.pick(q))  # tpyc: ok
    # `p` and `q` crossed by reference: a later write shows through each
    p.n = 7
    q.n = 8
    print("union after:", h.pick(p), t.pick(p), h.pick(q), t.pick(q))
    # The subject: a plain method's union pointees stay mutable; both write.
    m = UPlain()
    p2 = P(7)
    q2 = Q(8)
    print("union mut p:", m.pick_mut(p), t.pick_mut(p2))  # tpyc: ok
    print("union mut q:", m.pick_mut(q), t.pick_mut(q2))  # tpyc: ok
    print("union mut wrote:", p.n, p2.n, q.n, q2.n)
    via(P(4))
    via(Q(5))
