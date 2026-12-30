from enum import Enum
from typing import Protocol
from tpy import Own


class Color(Enum):
    RED = 1


class Named(Protocol):
    def inner(self) -> str: ...


class Bag[T]:
    items: list[T]

    def __init__(self, item: Own[T]) -> None:
        self.items = [item]

    def tag(self) -> str:
        return "private"
