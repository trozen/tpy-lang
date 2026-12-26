# A list repeat that needs one object at most, or holds nothing a copy could
# show, is silent. A read-only output is no evidence of sharing here: each
# line pins that nothing warns.
from typing import Final, Iterable
from tpy import int32

from fixtures import P

ONE: Final = 1


def counts() -> None:
    a = [P(1)] * 1  # tpyc: ok copy_gap(list-repeat-reference-elem-copy, extra, TpyListRepeat.elements)
    a[0].v = 9
    p = P(2)
    b = [p] * ONE  # tpyc: ok copy_gap(list-repeat-reference-elem-copy, extra, TpyListRepeat.elements)
    b[0].v += 1
    c = [P(3)] * 0  # tpyc: ok
    d = [P(3)] * -1  # tpyc: ok
    print("counts", a[0].v, b[0].v, len(c), len(d))


def values(n: int32) -> None:
    a = [0] * n  # tpyc: ok
    b = ["s"] * 2  # tpyc: ok
    c: list[P | None] = [None] * n  # tpyc: ok
    d = [(1, None)] * 3  # tpyc: ok
    a[0] = 5
    print("values", a[1], b[1], len(c), d[2][0])


def total(ps: Iterable[P]) -> int32:
    t = 0
    for p in ps:
        t += p.v
    return t


# Nothing asks for a list, so the repeat hands out its one object `n` times.
def lazy(n: int32) -> None:
    ps = [P(3)] * n  # tpyc: ok
    print("lazy", len(ps), total([P(4)] * n))  # tpyc: ok


# The spelling the warning asks for: a value for each place.
def separate() -> None:
    ps = [P(1) for _ in range(2)]  # tpyc: ok
    ps[0].v = 9
    print("separate", ps[1].v)


def main() -> None:
    counts()
    values(2)
    lazy(2)
    separate()
