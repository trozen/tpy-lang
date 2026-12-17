# A readonly value bound to a local declared mutable is refused at the
# binding, as at a mutable parameter.
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro: readonly[A]) -> None:
    p: A | None = ro  # tpyc: error(/Cannot pass readonly\[A\] as mutable A \| None in variable 'p' -- declare it 'readonly\[A\] \| None' or drop the annotation/)
    print(p is None)


f(A(1))
