# A nested tuple hole takes the readonly at its own position only: a readonly
# nested tuple is refused (BUGS.md#readonly-nested-tuple-local-rejects).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(ro_tt: readonly[tuple[tuple[A, A], A]]) -> None:
    y: tuple[tuple[A, _], _] = ro_tt  # tpyc: error(/Cannot pass readonly\[A\] as mutable A in variable 'y' \(tuple element 0\.0\)$/)
    print(y[1].n)


f(((A(1), A(2)), A(3)))
