# A generic call's `T` result in a generic body is refused as an `is` operand
# even where it borrows (`head` returns an element): the decider cannot tell
# it from a copy at `T = Own[A]` (BUGS.md#identity-open-t-borrow-result-rejects).
from tpy import ReferenceType, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def head[T](xs: list[T]) -> T:
    return xs[0]


def head_is[T: ReferenceType](xs: list[T], v: T) -> bool:
    return head(xs) is v  # tpyc: error(/a result of type 'T' may be a new object at some instantiations; bind it to a name first/)


xs = [A(1)]
print(head_is(xs, xs[0]))
