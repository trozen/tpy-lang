# A readonly tuple bound to a tuple local declared mutable is refused: readonly
# projects onto its reference element. (LANGUAGE_FEATURES "Readonly locals")
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(rt: readonly[tuple[A, int32]]) -> None:
    t: tuple[A, int32] = rt  # tpyc: error(/Cannot pass readonly\[A\] as mutable A/)
    print(t[1])


f((A(1), 2))
