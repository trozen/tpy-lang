# A class that other modules use.
from tpy import *


class Point:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    def move(self, dx: int32) -> "Point":
        self.x += dx
        return self


def origin() -> Own[Point]:
    return Point(0)
