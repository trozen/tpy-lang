# A `T: ReferenceType` operand against a concrete class is refused: `T` is
# not bounded by that class, so the two may be unrelated objects (stricter by
# design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import ReferenceType, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def same[T: ReferenceType](a: T, b: A) -> bool:
    return a is b  # tpyc: error(/'T' is not bounded by 'A' or a subclass of it/)


x = A(1)
print(same(x, x))
