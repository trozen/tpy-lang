# A generic `T | None` result joined with None (ternary / if-else branch
# merge): the joined local takes the result's own form, the twin's. At a
# class T that is the borrow `P*`, so a write through the joined local
# reaches the list element; at a value T it is the twin's
# `std::optional<int32_t>`, the call arm read whole into it.
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def first[T](xs: list[T]) -> T | None:
    for x in xs:
        return x
    return None


def via_ternary(xs: list[P], c: bool) -> int32:
    # the ternary join at a class T: `y` aliases `xs[0]`
    y = first(xs) if c else None  # tpyc: type(P | None)
    if y is not None:
        y.n += 1
        return xs[0].n
    return -1


def via_ternary_int(xs: list[int32], c: bool) -> int32:
    # the ternary join at a value T: the call's optional arm, read whole
    y = first(xs) if c else None  # tpyc: type(int32 | None)
    if y is not None:
        return y
    return -1


def via_branches(xs: list[int32], c: bool) -> int32:
    # the if-else join at a value T
    if c:
        z = first(xs)
    else:
        z = None
    if z is not None:
        return z
    return -1


def main() -> None:
    ps = [P(10), P(20)]
    print(via_ternary(ps, True))
    print(via_ternary(ps, False))
    xs = [int32(10), int32(20), int32(30)]
    print(via_ternary_int(xs, True))
    print(via_ternary_int(xs, False))
    print(via_branches(xs, True))
    print(via_branches(xs, False))


main()
