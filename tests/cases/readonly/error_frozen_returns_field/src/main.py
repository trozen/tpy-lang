# A frozen class's methods have a readonly `self`: returning a tuple field
# whose elements are references is refused at every one the return type hands
# out mutably. The message names the first and declares them all.
from dataclasses import dataclass
from tpy import int32


class Item:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __eq__(self, o: "Item") -> bool:
        return self.n == o.n

    def __hash__(self) -> int:
        return hash(self.n)


@dataclass(frozen=True)
class Frozen:
    items: tuple[int32, Item, Item]

    def get(self) -> tuple[int32, Item, Item]:
        return self.items  # tpyc: error(/Cannot return readonly\[Item\] as tuple element 1 at mutable return type 'tuple\[int32, Item, Item\]': 'get' is readonly in a frozen class; declare the return as 'tuple\[int32, readonly\[Item\], readonly\[Item\]\]'/)


def main() -> None:
    print(Frozen((1, Item(), Item())).get()[0])


main()
