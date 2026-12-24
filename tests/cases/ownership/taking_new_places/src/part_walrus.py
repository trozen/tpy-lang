# A walrus on its way into a place that takes ownership: with the names it
# binds and reads both dead, nothing is shared and nothing is copied for the
# program to see.
from tpy import Own, copy, int32

from fixtures import P, ident, take


class H:
    p: P

    def __init__(self, p: Own[P]) -> None:
        self.p = p


def name() -> None:
    xs: list[P] = []
    p = P(1)
    xs.append(q := p)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyMethodCall.param 0)
    print("name", xs[0].v)


def new_value() -> None:
    xs: list[P] = []
    xs.append(q := P(2))  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyMethodCall.param 0)
    print("new", xs[0].v)


def written_copy() -> None:
    xs: list[P] = []
    p = P(3)
    xs.append(q := copy(p))  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyMethodCall.param 0)
    xs[0].v = 9
    print("copy", p.v)


def nested() -> None:
    xs: list[P] = []
    p = P(4)
    xs.append(a := (b := p))  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyMethodCall.param 0)
    print("nested", xs[0].v)


def argument() -> None:
    p = P(5)
    print("argument", take(q := p))  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyCall.param 0)


def constructor() -> None:
    p = P(6)
    h = H(q := p)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyCall.param 0)
    print("constructor", h.p.v)


def returned() -> Own[P]:
    p = P(7)
    return (q := p)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyReturn.value)


def field() -> None:
    h = H(P(0))
    p = P(8)
    h.p = (q := p)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyAssign.value)
    print("field", h.p.v)


# The local shares what the walrus's name holds.
def bound_local() -> None:
    p = P(1)
    q = (z := p)  # tpyc: ok
    q.v = 5
    print("local", z.v, p.v)


def rebound() -> None:
    q = P(3)
    xs: list[P] = []
    # `q` is read on the same line, so its name does not count as dead.
    xs.append(q := P(q.v + 1))  # tpyc: warning(/copies P into owned storage/)
    print("rebound", xs[0].v)


def old_object() -> None:
    q = P(5)
    r = ident(q)
    xs: list[P] = []
    # `r` points into the object `q` named before.
    xs.append(q := P(6))  # tpyc: ok
    print("old object", xs[0].v, r.v)


# A walrus hands an owned parameter on: no "never consumed".
def consumed(o: Own[P], r: Own[P], s: Own[P], t: Own[P]) -> Own[P]:  # tpyc: ok
    xs: list[P] = []
    xs.append(a := o)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyMethodCall.param 0)
    h = H(P(0))
    h.p = (b := r)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyAssign.value)
    n = take(c := s)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyCall.param 0)
    print("consumed", xs[0].v, h.p.v, n)
    return (d := t)  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyReturn.value)


class T:
    t: tuple[int32, P]

    def __init__(self) -> None:
        self.t = (0, P(0))


# So does a walrus that is a member of a tuple.
def member_consumed(o: Own[P], r: Own[P], s: Own[P]) -> Own[tuple[int32, P]]:  # tpyc: ok
    ts: list[tuple[int32, P]] = []
    ts.append((1, (a := o)))  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyMethodCall.param 0 at 1)
    t = T()
    t.t = (1, (b := r))  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyAssign.value at 1)
    print("member consumed", ts[0][1].v, t.t[1].v)
    return (1, (c := s))  # tpyc: ok copy_gap(walrus-dead-names-copied, extra, TpyReturn.value at 1)


def number() -> None:
    ns: list[int32] = []
    ns.append(n := 3)  # tpyc: ok
    print("number", ns[0], n)


def main() -> None:
    name()
    new_value()
    written_copy()
    nested()
    argument()
    constructor()
    print("returned", returned().v)
    field()
    bound_local()
    rebound()
    old_object()
    number()
    p = consumed(P(1), P(2), P(3), P(4))
    print("returned", p.v)
    t = member_consumed(P(1), P(2), P(3))
    print("returned member", t[1].v)
