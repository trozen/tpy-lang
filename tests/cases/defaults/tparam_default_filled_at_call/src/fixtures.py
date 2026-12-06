# What the sections share: a class whose method writes it, and a move-only one.
from typing import Protocol

from tpy import Default, int32, nocopy


class Bumps(Default, Protocol):
    def bump(self) -> int32: ...


class Cell:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> int32:
        self.n += 1
        return self.n


@nocopy
class Solo:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> int32:
        self.n += 1
        return self.n
