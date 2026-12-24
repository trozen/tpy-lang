# A macro asking a receiver's member types gets the types the compiler gives
# them; member_mac.py holds the expected answers and refuses a difference.
from typing import Iterator
from tpy import Own, int32, int64

import part_classes
import part_receivers
from fixtures import Box, IntBox
from member_mac import (check_members, first_is, same_members,
                        x_as_first)


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


# Box[Item] written by hand.
class ItemBox:
    data: list[Item]
    val: Item

    def __init__(self, v: Own[Item], w: Own[Item]) -> None:
        self.data = [w]
        self.val = v

    def items(self) -> list[Item]:
        return self.data

    def first(self) -> Item:
        return self.data[0]

    def opt(self) -> Item | None:
        return self.data[0]

    def own(self) -> Own[list[Item]]:
        return []

    def many(self) -> Own[dict[str, list[Item]]]:
        return {}

    def pair(self) -> tuple[Item, int32]:
        return (self.val, 1)

    def __iter__(self) -> Iterator[Item]:
        for d in self.data:
            yield d


# A subclass of a generic answers at the base's arguments.
@check_members
def subclass(b: IntBox) -> int32:
    return b.first()


# A generic at arguments.
@check_members
def instance(b: Box[int32]) -> int32:
    return b.first()


# A generic at arguments answers as the hand-written class.
@same_members
def twin(a: ItemBox, b: Box[Item]) -> int32:
    return a.first().n + b.first().n


# Arguments that are themselves open: T is this function's.
@check_members
def open_instance[T](b: Box[list[T]]) -> int32:
    return len(b.first())


# A method's own U beside the caller's U in the receiver.
@check_members
def own_param[U](b: Box[list[U]]) -> int32:
    return b.size()


# The answer declares a local: alone, `x = 0` is an int32.
@x_as_first
def declared(b: Box[int64]) -> None:
    x = 0  # tpyc: type(int64)
    print("declared", x)


# A local declared by a class-typed answer aliases the element.
@x_as_first
def aliased(b: Box[Item]) -> int32:
    x = b.first()
    x.n += 10
    return b.first().n


# A call macro asking about its caller's first parameter.
def asked_by_call(b: IntBox) -> bool:
    return first_is("int32")


def main() -> None:
    print("subclass", subclass(IntBox(1, 2)))
    print("instance", instance(Box(1, 3)))
    print("twin", twin(ItemBox(Item(1), Item(2)), Box(Item(3), Item(4))))
    print("open_instance", open_instance(Box[list[int32]]([1], [1, 2])))
    print("own_param", own_param(Box[list[int32]]([1], [2])))
    declared(Box[int64](1, 2))
    print("aliased", aliased(Box(Item(1), Item(2))))
    print("asked_by_call", asked_by_call(IntBox(1, 2)))
    part_classes.main()
    part_receivers.main()


main()
