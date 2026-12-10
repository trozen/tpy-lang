# The compare rows -- `==`, `!=`, ordering -- of two values of one type
# parameter, at each form and each position a generic body compares in: the
# bare operator's answer, except that `!=` asks a declared `__ne__` and an
# ordering the left operand lacks asks the reflected one.
import asyncio
from typing import Iterator
from tpy import int32, Own, Span, copy
from fixtures import Rec, Other, NeRec, NE_LOG


def same[T](a: T, b: T) -> bool:
    return a == b  # tpyc: ok


def differ[T](a: T, b: T) -> bool:
    return a != b  # tpyc: ok


def lt[T](a: T, b: T) -> bool:
    return a < b  # tpyc: ok


def gt[T](a: T, b: T) -> bool:
    return a > b  # tpyc: ok


def same_at[T](xs: list[T], i: int32, j: int32) -> bool:
    return same(xs[i], xs[j])


def differ_at[T](xs: list[T], i: int32, j: int32) -> bool:
    return differ(xs[i], xs[j])


def lt_at[T](xs: list[T], i: int32, j: int32) -> bool:
    return lt(xs[i], xs[j])


def gt_at[T](xs: list[T], i: int32, j: int32) -> bool:
    return gt(xs[i], xs[j])


class Holder[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = copy(v)

    # method position: a field against a parameter
    def matches(self, v: T) -> bool:
        return self.v == v  # tpyc: ok


def holder_matches[T](xs: list[T], i: int32, j: int32) -> bool:
    return Holder[T](xs[i]).matches(xs[j])


# generator position
def eq_steps[T](xs: list[T], i: int32) -> Iterator[bool]:
    for x in xs:
        yield x == xs[i]  # tpyc: ok


# async position: compared after a suspension point
async def aeq[T](xs: list[T], i: int32, j: int32) -> bool:
    await asyncio.sleep(0)
    return xs[i] == xs[j]  # tpyc: ok


# comprehension position
def eq_cells[T](xs: list[T], y: T) -> Own[list[bool]]:
    return [x == y for x in xs]  # tpyc: ok


def eq_cells_at[T](xs: list[T], i: int32) -> Own[list[bool]]:
    return eq_cells(xs, xs[i])


def forms() -> None:
    ls: list[list[int32] | None] = [[1], [1], None, [2]]
    print("eq/opt_list/fn", same_at(ls, 0, 1), same_at(ls, 0, 2),
          same_at(ls, 2, 2), same_at(ls, 0, 3))
    us: list[Rec | Other] = [Rec(1), Rec(1), Other(1), Rec(2)]
    print("eq/union/fn", same_at(us, 0, 1), same_at(us, 0, 2), same_at(us, 0, 3))
    print("ne/union/fn", differ_at(us, 0, 1), differ_at(us, 0, 2))
    ts: list[tuple[Rec, int32]] = [(Rec(1), 2), (Rec(1), 2), (Rec(2), 2)]
    print("eq/tuple/fn", same_at(ts, 0, 1), same_at(ts, 0, 2))
    print("ne/tuple/fn", differ_at(ts, 0, 1), differ_at(ts, 0, 2))
    print("lt/tuple/fn", lt_at(ts, 0, 2), lt_at(ts, 2, 0), gt_at(ts, 2, 0))
    print("eq/int32/fn", same(1, 1), same(1, 2), differ(1, 2))
    print("eq/str/fn", same("a", "a"), same("a", "b"))
    print("lt/int32/fn", lt(1, 2), lt(2, 1), gt(2, 1))
    print("lt/str/fn", lt("a", "b"), gt("a", "b"))
    print("lt/rec/fn", lt(Rec(1), Rec(2)), lt(Rec(2), Rec(1)))
    # `a > b` with only `__lt__` is `b < a`, as CPython and the twin answer
    print("gt/rec/fn", gt(Rec(2), Rec(1)), gt(Rec(1), Rec(2)))
    nums = [1, 2, 3]
    sa: Span[int32] = nums
    sb: Span[int32] = nums
    print("eq/span/fn", same(sa, sb))
    print("eq/range/fn", same(range(3), range(3)), same(range(3), range(4)))
    # a declared `__ne__` runs, and need not be the negation of `__eq__`
    print("ne/ne_rec/fn", differ(NeRec(1), NeRec(1)), len(NE_LOG))


def positions() -> None:
    xs: list[Rec | None] = [Rec(1), Rec(1), None]
    print("eq/opt_rec/method", holder_matches(xs, 0, 1),
          holder_matches(xs, 0, 2), holder_matches(xs, 2, 2))
    print("eq/opt_rec/generator", list(eq_steps(xs, 0)))
    print("eq/opt_rec/async", asyncio.run(aeq(xs, 0, 1)),
          asyncio.run(aeq(xs, 0, 2)))
    print("eq/opt_rec/comprehension", eq_cells_at(xs, 0), eq_cells_at(xs, 2))
    ts: list[tuple[Rec, int32]] = [(Rec(1), 2), (Rec(3), 2)]
    print("eq/tuple/comprehension", eq_cells_at(ts, 0))


def main() -> None:
    forms()
    positions()
