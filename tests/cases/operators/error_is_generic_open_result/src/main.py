# An open `T` result is refused as an `is` operand: at `T = Own[A]` the
# property returns a new object; binding it to a name first compiles
# (stricter by design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import Own, ReferenceType, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Box[T: ReferenceType]:
    v: T

    def __init__(self, v: Own[T]) -> None:
        self.v = v

    @property
    def first(self) -> T:
        return self.v

    def has(self, x: T) -> bool:
        return self.first is x  # tpyc: error(/a result of type 'T' may be a new object at some instantiations; bind it to a name first/)


b = Box[A](A(1))
print(b.has(b.v))
