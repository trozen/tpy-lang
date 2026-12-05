# An element read off a container member of an open `T` result as an `is`
# operand: sema admits it (BUGS.md#identity-open-subscript-projection-admitted)
# and the lowering refuses the receiver (BUGS.md#call-rooted-container-field-index).
# The refusal must stay once the lowering admits that receiver: at
# `T = Own[Holder]` the result is a new object.
from typing import Protocol

from tpy import Own, int32


class Leaf:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class HasItems(Protocol):
    items: list[Leaf]


class Holder:
    items: list[Leaf]

    def __init__(self, child: Own[Leaf]) -> None:
        self.items = [child]


class Bag[T: HasItems]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def first(self) -> T:
        return self.items[0]

    def has(self, c: Leaf) -> bool:
        return self.first().items[0] is c  # tpyc: error(/subscript.recv.field_chain/)


bg = Bag[Holder]()
bg.items.append(Holder(Leaf(1)))
print(bg.has(bg.items[0].items[0]))
