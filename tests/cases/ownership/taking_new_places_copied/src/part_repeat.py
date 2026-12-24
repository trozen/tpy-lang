# A list repeat writes its element into every slot, and each slot holds its
# own copy, whatever the element is: a new value, a last use, a `copy()`.
# CPython puts the one object in all of them.
from typing import Final
from tpy import Array, Own, copy, int32

from fixtures import P

TWO: Final = 2


def elements(live: P) -> None:
    a = [P(1)] * 2  # tpyc: warning(/^each place gets its own copy of P; create a separate value for each$/)
    a[0].v = 9
    p = P(1)
    b = [p] * 2  # tpyc: warning(/each place gets its own copy of P/)
    b[0].v = 9
    q = P(1)
    c = [copy(q)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    c[0].v = 9
    d = [live] * 2  # tpyc: warning(/each place gets its own copy of P/)
    d[0].v = 9
    # CPython: 9 9 9 9 9
    print("element", a[1].v, b[1].v, c[1].v, d[1].v, live.v)
    e = [
        P(1),  # tpyc: warning(/each place gets its own copy of P/)
        P(2),  # tpyc: warning(/each place gets its own copy of P/)
    ] * 2
    e[1].v = 9
    # CPython: 1 9
    print("two elements", e[2].v, e[3].v)


def nested(live: P) -> None:
    a = [[0, 0]] * 2  # tpyc: warning(/each place gets its own copy of list\[int32\]/)
    a[0][0] = 9
    # CPython: 9
    print("nested list", a[1][0])
    b = [(P(1), 1)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    b[0][0].v = 9
    c = [(live, 1)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    c[0][0].v = 9
    d = [(copy(live), 1)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    d[0][0].v = 9
    # CPython: 9 9 9 9
    print("tuple element", b[1][0].v, c[1][0].v, d[1][0].v, live.v)


def first(ps: list[P]) -> int32:
    ps[0].v = 9
    return ps[1].v


def first_or(ps: list[P] | None) -> int32:
    return 0 if ps is None else first(ps)


class Held:
    ps: list[P]

    def __init__(self, n: int32) -> None:
        self.ps = [P(1)] * n  # tpyc: warning(/each place gets its own copy of P/)


def returned(n: int32) -> Own[list[P]]:
    return [P(1)] * n  # tpyc: warning(/each place gets its own copy of P/)


# With a count only the run knows, every slot that takes a list builds one.
def counts(n: int32) -> None:
    a = [P(1)] * TWO  # tpyc: warning(/each place gets its own copy of P/)
    b: Array[P, 2] = [P(1)] * 2  # tpyc: warning(/each place gets its own copy of P/)
    a[0].v = b[0].v = 9
    # CPython: 9 9
    print("known count", a[1].v, b[1].v)
    c: list[P] = [P(1)] * n  # tpyc: warning(/each place gets its own copy of P/)
    d = [P(1)] * n  # tpyc: warning(/each place gets its own copy of P/)
    d.append(P(2))
    e = first([P(1)] * n)  # tpyc: warning(/each place gets its own copy of P/)
    f = first_or([P(1)] * n)  # tpyc: warning(/each place gets its own copy of P/)
    # CPython: 9 9 9 9
    print("unknown count", first(c), first(d), e, f)
    h = Held(n)
    g = first(h.ps)
    h.ps = [P(1)] * n  # tpyc: warning(/each place gets its own copy of P/)
    # CPython: 9 9 9
    print("field and return", g, first(h.ps), first(returned(n)))


def generic[T](x: T) -> int32:
    xs = [x] * 2  # tpyc: warning(/each place gets its own copy of T if not a value type; create/)
    return len(xs)


def main() -> None:
    elements(P(1))
    nested(P(1))
    counts(2)
    print("generic", generic(P(1)))
