# `Array` is not on the concrete allow-list: a readonly array at a
# @readonly callee's `Array[P, 2]` parameter is still refused
# (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from tpy import readonly, int32, Array


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


@readonly
def first(xs: Array[P, 2]) -> int32:
    return xs[0].w


@readonly
def report(xs: Array[P, 2]) -> int32:
    return first(xs)  # tpyc: error(/Cannot pass readonly\[Array\[P, 2\]\] as mutable Array\[P, 2\] in argument 'xs'/)


def main() -> None:
    xs: Array[P, 2] = [P(1), P(2)]
    print(report(xs))


main()
