# An overloaded generator method's yield-copy check runs once the traits of
# the record it yields are solved, like an ordinary generator method's.
from typing import Iterator, overload

from tpy import int32


class Item:
    def __init__(self, x: int32) -> None:
        self.x = x


class Source:
    @overload
    def items(self, r: Item, x: int32) -> Iterator[tuple[Item, int32]]: ...
    @overload
    def items(self, r: Item, x: str) -> Iterator[tuple[Item, int32]]: ...
    def items(self, r: Item, x: int32 | str) -> Iterator[tuple[Item, int32]]:  # tpyc: ok
        yield (r, 1)


def main() -> None:
    item = Item(5)
    for r, n in Source().items(item, 0):
        r.x = 6  # the yielded element is the caller's object
    print("overloaded generator:", item.x)
