# A local tuple built from a name that is still used points at the object, so
# it asks for no copy: every class that cannot be copied may stand in one, and
# a write through the element reaches the object.
from __future__ import annotations
from tpy import Own, int32
from tplib.array_list import ArrayList
from fixtures import N


class HoldsN:
    n: N

    def __init__(self, k: int32) -> None:
        self.n = N(k)


class HoldsUnion:
    u: N | int32
    k: int32

    def __init__(self, k: int32) -> None:
        self.u = N(k)
        self.k = k


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        pass


def borrowed() -> None:
    a = N(1)
    t = (a, 1)  # tpyc: ok
    t[0].k = 11
    b = HoldsN(2)
    u = (b, 1)  # tpyc: ok
    u[0].n.k = 12
    c = HoldsUnion(3)
    v = (c, 1)  # tpyc: ok
    v[0].k = 13
    d = Closes(4)
    w = (d, 1)  # tpyc: ok
    w[0].k = 14
    e: ArrayList[N, 2] = ArrayList()
    x = (e, 1)  # tpyc: ok
    x[0].append(N(15))
    print("tuple", a.k, b.n.k, c.k, d.k, len(e))


class Plain:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Stores[T]:
    n: T

    def __init__(self, n: Own[T]) -> None:
        self.n = n


def first_generic(t: tuple[Own[Plain], Stores[N]]) -> Own[Plain]:
    t[1].n.k += 10
    p, _ = t
    return p


def first_written(t: tuple[Own[Plain], HoldsN]) -> Own[Plain]:
    t[1].n.k += 10
    p, _ = t
    return p


# Passing the tuple on copies the element it owns, not the one it points at.
def pass_on_generic(t: tuple[Own[Plain], Stores[N]]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    p = first_generic(t)  # tpyc: warning(/copies .*Plain.* into owned storage/)
    return p.k + t[1].n.k


def pass_on_written(t: tuple[Own[Plain], HoldsN]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    p = first_written(t)  # tpyc: warning(/copies .*Plain.* into owned storage/)
    return p.k + t[1].n.k


def passed_on() -> None:
    g = Stores(N(1))
    w = HoldsN(1)
    print("passed on", pass_on_generic((Plain(3), g)), g.n.k,
          pass_on_written((Plain(3), w)), w.n.k)


def bump(t: tuple[Own[Plain], HoldsN]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    t[0].k += 1
    t[1].n.k += 1
    return t[0].k + t[1].n.k


def bump_plain(t: tuple[Own[Plain], Plain]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    t[0].k += 1
    t[1].k += 1
    return t[0].k + t[1].k


# A tuple read again after the call hands over a copy of the element it owns,
# whether or not the element it points at could be copied.
def read_again() -> None:
    h = HoldsN(1)
    t = (Plain(2), h)
    # The parameter's own `Plain`: CPython bumps the one in `t`.
    a = bump(t)  # tpyc: warning(/copies .*Plain.* into owned storage/)
    p = Plain(1)
    u = (Plain(2), p)
    b = bump_plain(u)  # tpyc: warning(/copies .*Plain.* into owned storage/)
    print("read again", a, h.n.k, t[1].n.k, b, p.k, u[1].k)


def main() -> None:
    borrowed()
    passed_on()
    read_again()
