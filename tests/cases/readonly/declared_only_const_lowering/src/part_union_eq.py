# The read borrow and the mutable borrow of one reference union compare at
# `==` / `!=`: a readonly parameter against one the body writes.
from typing import Protocol, Self

from tpy import Own, ValueType, auto_readonly, int32, readonly


class Cat:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __eq__(self, o: "Cat") -> bool:
        return o.n == self.n


class Dog:
    def __init__(self, n: int32) -> None:
        self.n = n


type Pet = Cat | Dog


class Ark:
    def __init__(self, n: int32) -> None:
        self.n = n

    # An `auto_readonly` comparison dunder is one readonly variant: no
    # mutable half for a writable union operand to miss.
    def __eq__(self: auto_readonly[Self], o: "Ark") -> bool:
        return o.n == self.n


type Boat = Ark | Dog


def boats(a: Boat, b: Boat) -> bool:
    return a == b  # compares by value, not identity  # tpyc: ok


def mixed(a: readonly[Pet], b: Pet) -> bool:
    if isinstance(b, Dog):
        b.n += 1
    return a == b and not (b != a)  # the two borrow forms compare  # tpyc: ok


class Level[T: ValueType]:
    def __init__(self, n: int32) -> None:
        self.n = n

    # An `Own` of a value-bounded type parameter moves nothing in.
    def __eq__(self, other: Own[T]) -> bool:  # tpyc: ok
        return self.n == 4


class Weighs(Protocol):
    # An `Own` of a ValueType record declared after the protocol.
    def __eq__(self, other: Own["Grams"]) -> bool: ...  # tpyc: ok


class Grams(ValueType):
    def __init__(self, n: int32) -> None:
        self.n = n


class Scale:
    def __eq__(self, other: Own[Grams]) -> bool:
        return other.n == 1


def weighs[T: Weighs](x: T, g: Grams) -> bool:
    return x.__eq__(g)


def main() -> None:
    c = Cat(1)
    d = Dog(2)
    print("union eq", mixed(c, Cat(1)), mixed(c, Cat(2)), mixed(d, d), mixed(c, d))
    print("union eq written", d.n)
    print("union eq auto_readonly", boats(Ark(1), Ark(1)), boats(Ark(1), Ark(2)))
    print("value own eq", Level[int32](4) == 1, weighs(Scale(), Grams(1)),
          weighs(Scale(), Grams(2)))
