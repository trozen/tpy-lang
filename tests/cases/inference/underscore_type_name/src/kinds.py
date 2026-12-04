# The types the other modules import as `_`.
from enum import Enum
from typing import Protocol

from tpy import int32


class Color(Enum):
    RED = 1
    BLUE = 2


class Point:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


class Sized(Protocol):
    def size(self) -> int32: ...

