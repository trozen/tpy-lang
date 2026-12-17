# A tuple literal over a readonly element into a tuple local declared mutable
# is refused; the remedy is a copy of the element (no local binds the literal
# without one yet: BUGS.md#readonly-tuple-literal-local-copies).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro_a: readonly[A]) -> None:
    t: tuple[A, int32] = (ro_a, 1)  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in variable 't' \(tuple element 0\) -- use copy\(ro_a\) to store a mutable copy of the element/)
    print(t[1])


f(A(1))
