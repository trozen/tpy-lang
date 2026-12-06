# A readonly method's borrowed result handed to a generator parameter the
# body writes is refused before lowering.
from typing import Iterator
from tpy import int32, readonly


class Item:
    n: int32

    def __init__(self, x: int32) -> None:
        self.n = x


class Holder:
    item: Item

    def __init__(self) -> None:
        self.item = Item(5)

    @readonly
    def peek(self) -> readonly[Item]:
        return self.item


def gen(p: Item) -> Iterator[int32]:
    p.n += 1
    yield p.n


def main() -> None:
    h = Holder()
    for y in gen(h.peek()):  # tpyc: error(/Cannot pass readonly\[Item\] as mutable Item/)
        print(y)


main()
