# A member of a concrete type read off an open `T` result is refused as an
# `is` operand: at `T = Own[Holder]` that result is a new object, so its
# `child` is too (stricter by design: docs/LANGUAGE_FEATURES.md, Operators /
# Comparison).
from typing import Protocol

from tpy import Own, int32


class Leaf:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class HasLeaf(Protocol):
    child: Leaf


class Holder:
    child: Leaf

    def __init__(self, child: Own[Leaf]) -> None:
        self.child = child


class Bag[T: HasLeaf]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def first(self) -> T:
        return self.items[0]

    def has(self, c: Leaf) -> bool:
        return self.first().child is c  # tpyc: error(/the operand is read off a result of type 'T', which may be a new object at some instantiations; bind that result to a name first, then read the member off the name/)


def main() -> None:
    bg = Bag[Holder]()
    bg.items.append(Holder(Leaf(1)))
    print(bg.has(bg.items[0].child))


main()
