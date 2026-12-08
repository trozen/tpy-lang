# A `*args` pack is not on the concrete allow-list: a readonly argument at
# a @readonly callee's `*ps: P` is still refused
# (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


@readonly
def total(*ps: P) -> int32:
    s = 0
    for p in ps:
        s += p.w
    return s


@readonly
def pair(a: P, b: P) -> int32:
    return total(a, b)  # tpyc: error(/Cannot pass readonly\[P\] as mutable P in \*args element 0/)


def main() -> None:
    print(pair(P(1), P(2)))


main()
