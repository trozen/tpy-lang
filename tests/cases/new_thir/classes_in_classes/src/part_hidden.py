# Members with the name of a class that the type of a member names, before it and after it.
from typing import ClassVar
from tpy import *


class Color:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Field:
    # The field and its class have one name.
    Color: Color
    other: int32

    def __init__(self, n: int32) -> None:
        self.Color = Color(n)
        self.other = n


class Later:
    paint: Color
    Color: int32

    def __init__(self, c: Own[Color]) -> None:
        self.paint = c
        self.Color = 5


class Variable:
    paint: Color
    Color: ClassVar[int32] = 3

    def __init__(self, n: int32) -> None:
        self.paint = Color(n)


class Method:
    paint: Color

    def __init__(self, n: int32) -> None:
        self.paint = Color(n)

    def Color(self) -> int32:
        self.paint.n += 1
        return self.paint.n


class Both:
    paint: Color
    Color: int32

    def __init__(self, n: int32) -> None:
        self.paint = Color(n)
        self.Color = n

    # The class is what a method gives, takes and makes.
    def lent(self) -> "Color":
        return self.paint

    def made(self, c: "Color") -> "Own[Color]":
        new = Color(c.n + self.Color)
        new.n += 1
        return new


def main() -> None:
    f = Field(1)
    c = f.Color
    c.n += 10
    print("field", f.Color.n + f.other)
    later = Later(Color(2))
    c = later.paint
    c.n += 10
    print("later", later.paint.n + later.Color)
    v = Variable(3)
    c = v.paint
    c.n += 10
    print("variable", v.paint.n + Variable.Color)
    m = Method(4)
    c = m.paint
    c.n += 10
    print("method", m.Color())
    print("method", c.n)
    b = Both(5)
    b.lent().n += 10
    c = b.made(b.lent())
    c.n += 100
    print("both", b.paint.n)
    print("both", c.n)
