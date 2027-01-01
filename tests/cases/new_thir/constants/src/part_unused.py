# A module of the user is in C++ with all it has, also where the program uses nothing of it.
from typing import ClassVar, Final
from tpy import *

ZERO: Final[int] = 0
# Python works it out at the import, so a C++ program that left it out could miss an error.
SHARE: Final[int] = 7 // (ZERO + 2)


def unused(n: int32 = 4) -> int32:
    return helper(n) + 1


def helper(n: int32) -> int32:
    return n * 2


class Unused:
    LOW: Final[int32] = 3
    made: ClassVar[int32] = LOW
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def more(self) -> int32:
        return self.n + Unused.LOW


# It gets its constructor from the compiler.
class Plain:
    n: int32 = Unused.LOW
