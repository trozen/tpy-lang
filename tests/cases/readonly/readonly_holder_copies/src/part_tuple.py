# Tuples: an outer readonly does not reach an `Own[A]` element (the twin of
# a scalar `readonly[Own[A]]`); an `Own[readonly[A]]` element is held
# readonly, and an unpack binds it by reference.
from tpy import Own, int32, readonly

from fixtures import A, N, show, take, taken


@readonly
def take_ro(t: tuple[A, Own[A]]) -> int32:  # tpyc: warning(/never consumed/)
    return t[0].v + t[1].v


def take_ex(t: readonly[tuple[A, Own[A]]]) -> int32:  # tpyc: warning(/never consumed/)
    return t[0].v + t[1].v


def fwd(t: readonly[tuple[A, Own[A]]]) -> int32:
    r = take_ro(t)  # tpyc: warning(/copies tuple\[A, Own\[A\]\] into owned storage/)
    # the last use hands the owned element on.
    return r + take_ex(t)  # tpyc: ok


# no "never consumed" for a tuple whose owned element is readonly.
def unpack(t: tuple[Own[readonly[A]], int32]) -> int32:
    a, n = t
    show("tuple unpack", a)
    del a  # tpyc: ok
    return n


# a mixed tuple: the unpack binds the readonly element by reference and
# hands the mutable one on, which moves; the readonly one is copied (warned)
# where an owning sink takes it.
def mixed(t: tuple[Own[readonly[A]], Own[N]]) -> int32:
    a, n = t
    return taken(n) + take(a)  # tpyc: warning(/copies A into owned storage/)


# the twin with both elements owned mutable moves whole.
def owned_return(t: tuple[Own[N], Own[N]]) -> tuple[Own[N], Own[N]]:
    return t  # tpyc: ok


# a named readonly Optional element returned whole: the holder copies it,
# into a result declared readonly too.
def opt_elem_return(t: tuple[Own[readonly[A]] | None, int32]
                    ) -> tuple[Own[readonly[A]] | None, int32]:
    return t  # tpyc: warning(/copies A \| None into owned storage \(tuple element 0\)/)


def mkt(v: int32) -> tuple[Own[readonly[A]], int32]:
    return (A(v), v)


def mkt_ro(v: int32) -> Own[tuple[readonly[A], int32]]:
    return (A(v), v)


# a fresh tuple's readonly element, in either spelling, lands in a target
# holding it readonly.
def fresh_unpack() -> int32:
    a, n = mkt(5)
    b, m = mkt_ro(6)
    show("fresh unpack", b)
    del b  # tpyc: ok
    return take(a) + n + m  # tpyc: warning(/copies A into owned storage/)


# a return under `finally` copies the readonly element before it runs.
def finally_return(t: tuple[Own[readonly[A]], int32]) -> tuple[Own[A], int32]:
    try:
        return t  # tpyc: warning(/copies A into owned storage/)
    finally:
        print("tuple finally")


def main() -> None:
    p = A(1)
    print("tuple fwd", fwd((p, A(2))))
    n = unpack((A(3), 4))
    print("tuple unpack n", n)
    print("tuple mixed", mixed((A(7), N(8))))
    o = owned_return((N(15), N(16)))
    print("tuple owned return", o[0].n, o[1].n)
    e = opt_elem_return((A(17), 17))
    print("tuple opt elem return", e[0] is not None, e[1])
    n = fresh_unpack()
    print("tuple fresh unpack", n)
    r = finally_return((A(9), 10))
    show("tuple finally", r[0])
