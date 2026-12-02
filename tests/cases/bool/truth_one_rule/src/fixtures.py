# Classes the truth-test sections share: one per truth rule.
from enum import Enum
from tpy import int32, int64, uint64


class Plain:
    # no __bool__, no __len__: always true
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Flag:
    def __init__(self, on: bool) -> None:
        self.on = on

    def __bool__(self) -> bool:
        return self.on


class Bag:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __len__(self) -> int32:
        return self.n


class Mode(int, Enum):
    # an int-mixin enum: a member's truth is its value
    OFF = 0
    ON = 1


class Color(Enum):
    # a plain enum member is always true
    BLACK = 0
    RED = 1
