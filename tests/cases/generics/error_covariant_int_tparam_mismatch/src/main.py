# A covariant record's integer type argument is invariant: `Pen[Dog, 5]` does
# not convert to `Pen[Animal, 2]`.
from tpy import Covariant, Own, int32


class Animal:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Dog(Animal):
    def __init__(self, k: int32) -> None:
        super().__init__(k)


class Pen[T, N: int](Covariant[T]):
    def __init__(self, a: Own[T]) -> None:
        self.a = a


def main() -> None:
    p: Pen[Animal, 2] = Pen[Dog, 5](Dog(1))  # tpyc: error(/Type mismatch/)
    print(p.a.k)


main()
