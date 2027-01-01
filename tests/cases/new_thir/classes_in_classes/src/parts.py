# The classes that the other files put into objects of their own.
from tpy import *


def long(name: str) -> str:
    return name + ", long enough for the heap"


class Point:
    x: int
    name: str

    def __init__(self, x: int, name: str) -> None:
        self.x = x
        self.name = name

    def move(self, by: int) -> "Point":
        self.x += by
        return self


# `Box` stands before the class of its field: C++ needs that one first.
class Box:
    tag: str
    lid: "Lid"

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.lid = Lid(tag + ", on a lid")


class Lid:
    at: Point
    weight: float

    def __init__(self, name: str) -> None:
        self.at = Point(1, name)
        self.weight = 0.5


def show(p: Point) -> None:
    print("show", p.x)
    print("show", p.name)
