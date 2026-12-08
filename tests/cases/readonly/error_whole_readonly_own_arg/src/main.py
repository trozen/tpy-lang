# An `Own[...]` part is not on the concrete allow-list: a readonly tuple
# at a @readonly callee's `tuple[P, Own[P]]` parameter is still refused
# (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from tpy import readonly, int32, Own


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


@readonly
def take_tup_own(t: tuple[P, Own[P]]) -> int32:
    return t[0].w + t[1].w


@readonly
def caller_tup_own(t: tuple[P, P]) -> int32:
    return take_tup_own(t)  # tpyc: error(/Cannot pass readonly\[P\] as mutable P in argument 't' \(tuple element 0\)/)


def main() -> None:
    print(caller_tup_own((P(3), P(4))))


main()
