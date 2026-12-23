# Declares an `Item` of its own, reached from part_classes through `Holder`.
from tpy import Own, int32


class Item:
    code: str

    def __init__(self, code: str) -> None:
        self.code = code

    def tag(self) -> str:
        return self.code + "!"


class Shelf[T]:
    top: T

    def __init__(self, top: Own[T]) -> None:
        self.top = top

    def peek(self) -> T:
        return self.top


class Holder:
    item: Item
    shelf: Shelf[int32]

    def __init__(self) -> None:
        self.item = Item("a")
        self.shelf = Shelf(7)
