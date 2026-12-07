# A covariant record with an `N: int` parameter: its friend declaration keeps
# the record's kinds and bounds, and its converting constructor keeps `N`
# invariant.
from typing import Protocol

from tpy import Covariant, Own, int32


class Named(Protocol):
    def name(self) -> str: ...


class Animal:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def name(self) -> str:
        return "animal"


class Dog(Animal):
    def __init__(self, k: int32) -> None:
        super().__init__(k)


class Pen[T, N: int](Covariant[T]):  # tpyc: ok
    def __init__(self, a: Own[T]) -> None:
        self.a = a

    def size(self) -> int32:
        return N

    def __str__(self) -> str:
        return str(N)


def show(p: Pen[Animal, 2]) -> None:
    print("covariant", p.size(), p.a.k)


# Only the alternative with the same `N` accepts the converted record.
def mk() -> Own[Pen[Animal, 2] | Pen[Animal, 5]]:
    return Pen[Dog, 5](Dog(3))  # tpyc: ok


# A protocol bound: the friend keeps the constraint (a bound naming a sibling
# parameter is BUGS.md#covariant-friend-dependent-bound).
class Basket[T: Named, N: int](Covariant[T]):  # tpyc: ok
    def __init__(self, a: Own[T]) -> None:
        self.a = a

    def size(self) -> int32:
        return N


def main() -> None:
    # A temporary: a named argument is BUGS.md#covariant-lvalue-arg-conversion.
    show(Pen[Dog, 2](Dog(1)))  # tpyc: ok
    u = mk()
    print("covariant union", u)
    b: Basket[Animal, 3] = Basket[Dog, 3](Dog(7))  # tpyc: ok
    print("covariant bound", b.size(), b.a.k, b.a.name())
