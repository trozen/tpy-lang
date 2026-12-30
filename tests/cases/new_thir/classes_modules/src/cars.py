# A class whose methods take objects of a class of another module.
from tpy import *
from shapes import Point


class Car:
    pos: int32

    def __init__(self, p: Point) -> None:
        self.pos = p.x

    def go(self, p: Point) -> None:
        self.pos += p.x
        p.x = 0

    def where(self) -> Own[Point]:
        return Point(self.pos)


def where(k: int32) -> Own[Point]:
    return Point(k)


def same(p: Point) -> Point:
    return p
