# A tuple literal over a readonly element bound to a tuple local declared
# readonly as a whole is refused; the remedy copies the readonly element
# first (BUGS.md#readonly-tuple-literal-local-copies).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro_a: readonly[A]) -> None:
    t: readonly[tuple[A, int32]] = (ro_a, 1)  # tpyc: error(/the local would copy its reference elements; copy the readonly element \(copy\(ro_a\)\) and declare the readonly per element \('tuple\[readonly\[A\], int32\]'\) or drop the annotation/)
    print(t[1])


f(A(1))
