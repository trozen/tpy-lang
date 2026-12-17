# A readonly value rebinding a local declared mutable is refused at the rebind.
# (LANGUAGE_FEATURES "Readonly locals")
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro: readonly[A], m: A) -> None:
    p: A | None = m
    p = ro  # tpyc: error(/Cannot pass readonly\[A\] as mutable A \| None in reassignment to 'p' -- declare it/)
    print(p is None)


f(A(1), A(2))
