# A walrus element in a borrow-form tuple literal is refused, though no other
# element reads its target (a read beside it is refused first, by the
# walrus-order rule: BUGS.md#subexpression-right-to-left-eval).
from tpy import int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def pair(t: tuple[A, A]) -> None:
    print(t[0].n, t[1].n)


def f() -> None:
    b = A(1)
    # The walrus element rebinding `b` is the subject.
    pair((A(3), (b := A(2))))  # tpyc: error(/this construct is not yet supported by C\+\+ code generation/)


f()
