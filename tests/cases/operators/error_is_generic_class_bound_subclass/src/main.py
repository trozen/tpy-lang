# A `T` bounded by class `A` relates only to `A` or a base of it: against a
# subclass of `A` the `is` is refused (stricter by design:
# docs/LANGUAGE_FEATURES.md, Operators / Comparison).
from tpy import int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B(A):
    def __init__(self, n: int32) -> None:
        super().__init__(n)


def same[T: A](a: T, b: B) -> bool:
    return a is b  # tpyc: error(/'T' is not bounded by 'B' or a subclass of it/)


x = B(1)
print(same(x, x))
