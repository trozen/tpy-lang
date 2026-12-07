# A walrus target read by a sibling operand is refused: operand order is not
# fixed (docs/LANGUAGE_FEATURES.md "Walrus order").
from tpy import Own, int32


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def mk(n: int32) -> Own[P]:
    return P(n)


def take(p: Own[P]) -> int32:
    return p.n


def main() -> None:
    # `take(t)` reads the `t` the left operand assigns.
    k = (t := mk(4)).n + take(t)  # tpyc: error(/'t' is assigned with ':=' and used in the same statement, where TPy does not fix the order of evaluation; put the assignment and the use in separate statements/)
    print(k)


main()
