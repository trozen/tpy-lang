# Defines the types the consumer names through this module and a bridge.
from enum import Enum
from typing import Protocol
from tpy import int32


class Item:
    def __init__(self, v: int32) -> None:
        self.v = v

    def val(self) -> int32:
        return self.v


class Color(Enum):
    RED = 1


class HasV(Protocol):
    v: int32


type Alias = Item
type Num = int32
