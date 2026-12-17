# A readonly tuple's reference element unpacked into a local declared mutable
# is refused, naming the readonly declaration as the escape.
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(rt: readonly[tuple[A, int32]]) -> None:
    p: A = A(0)
    k = 0
    p, k = rt  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in tuple unpacking -- declare it 'readonly\[A\]' or drop the annotation/)
    print(p.n, k)


f((A(1), 2))
