# Tuple and Array parameters, a library binding's `Iterable` parameter,
# tuples whose `Own` element takes a copy, and a readonly owned tuple
# forwarded on.
from typing import Callable, Iterator, Self
from fixtures import P
from tpy import readonly, int32, Array, Own


# Tuple parameter.
@readonly
def tup_ro(t: tuple[P, P, int32]) -> str:
    return f"{t[0].w + t[2]} {t[0] is t[1]}"


def tup_ex(t: readonly[tuple[P, P, int32]]) -> str:
    return f"{t[0].w + t[2]} {t[0] is t[1]}"


@readonly
def tup_pass(t: tuple[P, P, int32]) -> str:
    return f"{tup_ro(t)} {tup_ex(t)}"  # tpyc: ok


# Array parameter.
@readonly
def first_ro(xs: Array[P, 2], ys: Array[P, 2]) -> str:
    return f"{xs[0].w} {xs is ys}"


def first_ex(xs: readonly[Array[P, 2]], ys: readonly[Array[P, 2]]) -> str:
    return f"{xs[0].w} {xs is ys}"


@readonly
def array_pass(xs: Array[P, 2]) -> str:
    return f"{first_ro(xs, xs)} {first_ex(xs, xs)}"  # tpyc: ok


# `iter()`, a `@readonly` binding, takes a readonly list; its elements come
# back readonly (a write through one is refused:
# error_readonly_iter_element_write).
class Bag:
    items: list[P]

    def __init__(self) -> None:
        self.items = [P(1), P(2)]

    @readonly
    def __iter__(self) -> Iterator[readonly[P]]:
        return iter(self.items)  # tpyc: ok


class BagEx:
    items: list[P]

    def __init__(self) -> None:
        self.items = [P(3), P(4)]

    def __iter__(self: readonly[Self]) -> Iterator[readonly[P]]:
        return iter(self.items)  # tpyc: ok


# A tuple parameter whose `Own` element sits beside value elements only takes
# a copy of the readonly tuple, warned, in both spellings. The callees only
# read `t`, so the copy they own is never consumed, which warns too.
@readonly
def own_ro(t: tuple[int32, Own[P]]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    return t[0] + t[1].w


def own_ex(t: readonly[tuple[int32, Own[P]]]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    return t[0] + t[1].w


@readonly
def own_pass(t: tuple[int32, P]) -> str:
    return f"{own_ro(t)} {own_ex(t)}"  # tpyc: warning(/copies tuple\[int32, P\] into owned storage/)


# So does one whose `Own` element sits beside a `readonly[...]` element
# (beside a mutable borrowed one the conversion does not build:
# BUGS.md#readonly-tuple-own-part-gpp).
@readonly
def own_ro_ro(t: tuple[readonly[P], Own[P]]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    return t[0].w + t[1].w


def own_ro_ex(t: readonly[tuple[readonly[P], Own[P]]]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    return t[0].w + t[1].w


@readonly
def own_ro_pass(t: tuple[P, P]) -> str:
    return f"{own_ro_ro(t)} {own_ro_ex(t)}"  # tpyc: warning(/copies tuple\[P, P\] into owned storage/)


# The same tuple type at a callable value's parameter takes the same copy.
def own_value_pass(f: Callable[[readonly[tuple[readonly[P], Own[P]]]], int32],
                   t: readonly[tuple[P, P]]) -> int32:
    return f(t)  # tpyc: warning(/copies tuple\[P, P\] into owned storage/)


# A readonly `tuple[P, Own[P]]` parameter forwarded to the same type, in
# both spellings.
@readonly
def fwd_take_ro(t: tuple[P, Own[P]]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    return t[0].w + t[1].w


def fwd_take_ex(t: readonly[tuple[P, Own[P]]]) -> int32:  # tpyc: warning(/owned tuple param 't' is never consumed/)
    return t[0].w + t[1].w


def fwd_ro(t: readonly[tuple[P, Own[P]]]) -> int32:
    return fwd_take_ro(t)  # tpyc: ok


def fwd_ex(t: readonly[tuple[P, Own[P]]]) -> int32:
    return fwd_take_ex(t)  # tpyc: ok


def main() -> None:
    p = P(5)
    xs: Array[P, 2] = [P(1), P(2)]
    bag = Bag()
    bag_ex = BagEx()
    for _ in range(2):
        print("tuple", tup_pass((p, p, 1)))
        print("array", array_pass(xs))
        print("iter", [q.w for q in bag], [q.w for q in bag_ex])
        print("own element", own_pass((3, p)))
        print("own beside readonly", own_ro_pass((p, P(2))))
        print("own callable value", own_value_pass(own_ro_ex, (p, P(2))))
        print("own forwarded", fwd_ro((p, P(2))), fwd_ex((p, P(2))))
        p.w += 1
        xs[0].w += 1
        bag.items[0].w += 1
        bag_ex.items[0].w += 1
