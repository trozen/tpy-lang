# A queued protocol check still refuses: a @nocopy class is not Copyable (LANGUAGE_FEATURES.md
# "Copyable Marker Protocol"), reported before a later class's own queued error.
from typing import Protocol

from tpy import Copyable, ValueType, nocopy


@nocopy
class Item:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Factory(Protocol):
    def make(self, item: Item) -> Copyable: ...


class Maker(Factory):  # tpyc: error(/Class 'Maker' does not conform to protocol 'Factory': method 'make' has wrong signature/)
    def make(self, item: Item) -> Item:
        return item


@nocopy
class Later(ValueType):
    x: int


print("unreached")
