# A member read off an open `T` result is refused as an `is` operand, the
# message naming the `T` result it is read off (not the member's own type
# parameter `V`) and binding that result: at `T = Own[Holder]` that result is
# a new object (stricter by design: docs/LANGUAGE_FEATURES.md, Operators /
# Comparison).
from typing import Protocol

from tpy import Own, ReferenceType, int32


class Leaf:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class HasChild[V](Protocol):
    child: V


class Holder:
    child: Leaf

    def __init__(self, child: Own[Leaf]) -> None:
        self.child = child


class Bag[V: ReferenceType, T: HasChild[V]]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def first(self) -> T:
        return self.items[0]

    def has(self, c: V) -> bool:
        return self.first().child is c  # tpyc: error(/the operand is read off a result of type 'T', which may be a new object at some instantiations; bind that result to a name first, then read the member off the name/)


bg = Bag[Leaf, Holder]()
bg.items.append(Holder(Leaf(1)))
print(bg.has(bg.items[0].child))
