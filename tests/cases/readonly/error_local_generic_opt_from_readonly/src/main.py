# A generic's readonly element into a `T | None` local declared mutable is
# refused at the binding, as its concrete twin is.
from tpy import readonly


def first[T](xs: readonly[list[T]]) -> bool:
    p: T | None = xs[0]  # tpyc: error(/Cannot pass readonly\[T\] as mutable T \| None in variable 'p' -- declare it 'readonly\[T\] \| None' or drop the annotation/)
    return p is not None


class A:
    def __init__(self, n: int) -> None:
        self.n = n


print(first([A(1)]))
