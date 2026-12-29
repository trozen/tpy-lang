# A @pure method's `self` is readonly, so returning its field at a plain
# return type is refused as in a @readonly method, naming @pure.
from tpy import int32, pure


class Item:
    n: int32

    def __init__(self) -> None:
        self.n = 0


class Box:
    item: Item

    def __init__(self) -> None:
        self.item = Item()

    @pure
    def get(self) -> Item:
        return self.item  # tpyc: error(/Cannot return readonly\[Item\] at mutable return type 'Item': 'get' is readonly as @pure; declare the return as 'readonly\[Item\]'/)


def main() -> None:
    print(Box().get().n)


main()
