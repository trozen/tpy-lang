# Comparisons, truth and `a[k]` of objects run the methods that the class has for them, in
# Python's order. Operands print where that order shows.
import part_elements
import part_methods
import part_reflected
import part_truth
from shapes import Point, Text, give
from tpy import *


class Pair:
    a: Point
    is_same: bool

    def __init__(self, a: Point, b: Point) -> None:
        self.a = Point(0)
        # In a constructor, on what it is given.
        self.is_same = a == b

    def is_less(self, other: Point) -> bool:
        # In a method, on a field.
        return self.a < other

    def __eq__(self, other: "Pair") -> bool:
        return self.a == other.a and self.is_same == other.is_same


def compared(a: Point, b: Point) -> None:
    print("==", a == b)
    print("==", a == a)
    print("==", a != b)
    print("==", not a == b)
    # `>` is the `<` of the right one: its operands still run from left to right.
    print("<", a < b)
    print("<", a > b)
    print("<", a <= b)
    print("<", a >= b)
    x = give(3, "a") > give(4, "b")
    print("left to right:", x)
    x = give(3, "c") != give(3, "d")
    print("left to right:", x)
    # A class with a `!=` of its own.
    x = Text("a") != Text("a")
    print("ne:", x)
    x = Text("a") == Text("a")
    print("ne:", x)


def chained(a: Point, b: Point) -> None:
    # The middle one runs once, the last one only if it is needed.
    x = a < give(2, "middle") < give(9, "last")
    print("chain:", x)
    x = b < give(1, "middle") < give(9, "never")
    print("chain:", x)
    x = give(1, "first") < b < give(3, "last") < give(4, "end")
    print("chain:", x)
    x = a < b < Point(3) < give(4, "end")
    print("chain:", x)


def changed(a: Point) -> bool:
    b = a
    b.n += 1
    # Both names have one object.
    return a == b


def main() -> None:
    a = Point(1)
    b = Point(2)
    compared(a, b)
    chained(a, b)
    print("changed:", changed(a))
    print("changed:", a == b)
    print("changed:", a.n)
    p = Pair(a, b)
    print("pair:", p.is_same)
    print("pair:", p.is_less(b))
    print("pair:", p == Pair(a, b))
    print("pair:", p != Pair(a, a))
    p.a.n = 7
    print("pair:", p == Pair(a, b))


main()
part_truth.main()
part_elements.main()
part_reflected.main()
part_methods.main()
# In module code.
left = Point(1)
right = Point(1)
print("module:", left == right)
print("module:", left < right <= left)
right.n = 5
print("module:", left == right)
print("module:", left < right <= left)
flag = part_truth.Flag("module", 2)
while flag.use():
    x = bool(flag and left == right)
    print("module:", x)
points = part_elements.Points()
at = points[0]
at.n = 7
points[1] = Point(8)
points[1].n += points[0].n
print("module:", points.p.n)
print("module:", points.q.n)
counted = part_methods.Counted()
counted.part().n += counted[0].n
print("module:", part_methods.look(counted))
print("module:", part_methods.Keeps()[Point(3)].n)
