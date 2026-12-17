# A mixed tuple parameter (a readonly leaf beside an owned one) stored whole
# into a list literal does not lower (BUGS.md#nocopy-tuple-whole-literal-generic-rejects).
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def f(t: tuple[Own[readonly[A]], Own[A]]) -> int32:
    xs = [t]  # tpyc: error(/expr\.container_literal/)
    return xs[0][1].v


print(f((A(1), A(2))))
