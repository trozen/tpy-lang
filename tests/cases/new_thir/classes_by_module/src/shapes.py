# The classes that `main.py` names by way of this module.
from tpy import *


class Point:
    x: int32
    y: int32

    def __init__(self, x: int32, y: int32 = 1) -> None:
        self.x = x
        self.y = y

    def move(self, by: int32) -> None:
        self.x += by


def same(p: Point) -> Point:
    return p
