# The other half of `left`.
from __future__ import annotations
from tpy import *
import left


class Right:
    n: int32
    name: str

    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name

    def eat(self, p: left.Left) -> None:
        self.n += p.n
        p.n = 100
