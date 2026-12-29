# An arm that also takes None (`case A(n=1) | None`) leaves the subject
# `A | None`, so passing it on to an `A` parameter is refused.
from tpy import int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def g(a: A) -> int32:
    return a.n


def f(m: A | None) -> int32:
    match m:
        case A(n=1) | None:
            return g(m)  # tpyc: error(/expected A, got A \| None/)
        case _:
            return 0


def main() -> None:
    print(f(A(1)))


main()
