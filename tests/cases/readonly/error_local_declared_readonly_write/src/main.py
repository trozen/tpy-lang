# A write through a local declared readonly is refused at the write, whatever
# was bound into it. (LANGUAGE_FEATURES "Readonly locals")
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(m: A) -> None:
    r: readonly[A] = m
    r.n = 3  # tpyc: error(/Cannot mutate readonly reference/)


f(A(1))
