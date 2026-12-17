# A tuple hole takes the readonly at its own position only: the spelled `A`
# is mutable, so a readonly tuple is refused.
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro_t: readonly[tuple[A, A]]) -> None:
    x: tuple[A, _] = ro_t  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in variable 'x' \(tuple element 0\) -- use copy\(ro_t\) to store a mutable copy, declare it 'readonly\[tuple\[A, A\]\]', or drop the annotation/)
    x[0].n = 9
    print(x[0].n)


f((A(1), A(2)))
