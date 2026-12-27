# An operator whose only method is declared mutating is refused on a readonly
# object, as its explicit call is.
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly(False)
    def __add__(self, k: int32) -> int32:
        self.n += k
        return self.n


def f(a: readonly[A]) -> None:
    print(a + 1)  # tpyc: error(/Cannot call non-readonly method '__add__' on readonly reference: 'A.__add__' is declared @readonly\(False\), so it does not run on a readonly receiver/)


f(A(1))
