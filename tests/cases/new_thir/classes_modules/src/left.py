# This module and `right` need each other: each has a class that works with objects of the other's.
from __future__ import annotations
from tpy import *
import right


class Left:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def eat(self, r: right.Right) -> None:
        self.n += r.n
        r.n = 10

    def more(self, r: right.Right) -> right.Right:
        r.n += self.n
        return r


def twice(r: right.Right) -> int32:
    return r.n * 2
