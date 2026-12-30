from enum import Enum
from typing import Protocol
from tpy import Own
from ._a import Bag as BagA, Color as ColorA, Named as NamedA


class Color(Enum):
    RED = 5


class Named(Protocol):
    def own(self) -> str: ...


class Bag[T]:
    items: list[T]

    def __init__(self, item: Own[T]) -> None:
        self.items = [item]

    def tag(self) -> str:
        return "own"
