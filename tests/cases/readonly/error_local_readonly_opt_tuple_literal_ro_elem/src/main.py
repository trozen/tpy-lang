# The Optional twin: a tuple literal over a readonly element bound to a local
# declared `readonly[tuple[...]] | None` is refused; the remedy copies the
# element and drops the annotation (BUGS.md#readonly-tuple-literal-local-copies).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro_a: readonly[A]) -> None:
    t: readonly[tuple[A, int32]] | None = (ro_a, 1)  # tpyc: error(/the local would copy its reference elements; copy the readonly element \(copy\(ro_a\)\) and drop the annotation$/)
    print(t is None)


f(A(1))
