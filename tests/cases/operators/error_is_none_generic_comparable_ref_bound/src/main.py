# `x is None` on a `ComparableRef`-bounded `T` is refused, as at every
# protocol bound: a sub-protocol of `ReferenceType` admits a nullable type
# argument (BUGS.md#reference-type-subprotocol-unsound), so it does not
# decide the test (stricter by design: docs/LANGUAGE_FEATURES.md, Operators /
# Comparison).
from tpy import ComparableRef, int32


class A:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __lt__(self, other: 'A') -> bool:
        return self.n < other.n


def is_none[T: ComparableRef](a: T) -> bool:
    if a is None:  # tpyc: error(/'a' is a 'T', which may be None at some instantiations.*spell its type 'T \| None'/)
        return True
    return False


print(is_none(A(1)))
