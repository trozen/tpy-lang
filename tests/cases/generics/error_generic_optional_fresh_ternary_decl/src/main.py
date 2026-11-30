# A generic `V | None` local declared from a ternary with a fresh arm is
# refused: no row of the pointer local's takes a fresh arm into storage of
# the declaration's own, which a reference V needs.
from tpy import Own, copy, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def mk[V](x: V) -> Own[V | None]:
    return copy(x)


def f[V](x: V, c: bool) -> bool:
    m = mk(x) if c else None  # the refused declaration  # tpyc: error(/expr\.ifexpr/)
    return m is None


def main() -> None:
    print(f(P(1), True))


main()
