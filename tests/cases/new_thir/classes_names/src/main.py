# Objects of a class with several names: each change is made through one name and read through
# another. The other files: names that change what they refer to, loops, what runs first.
from tpy import *
from part_jumps import jumps
from part_loops import loops
from part_order import order
from part_rebind import rebind
from part_same_names import same_names


class Point:
    x: int32
    name: str

    def __init__(self, x: int32, name: str) -> None:
        self.x = x
        self.name = name

    def move(self, dx: int32) -> None:
        self.x += dx

    @readonly
    def twice(self) -> int32:
        return self.x * 2

    def me(self) -> "Point":
        return self

    def farther(self, other: "Point") -> "Point":
        if self.x > other.x:
            return self
        return other


def show(p: Point) -> None:
    print("show", p.name)
    print("show", p.x)


def make(n: int32) -> Own[Point]:
    return Point(n, "made")


def look(p: readonly[Point]) -> int32:
    return p.twice() + p.x


def seen(p: readonly[Point]) -> readonly[Point]:
    return p


def both(a: Point, b: Point) -> int32:
    a.x = 5
    return b.x


def first() -> None:
    p = Point(1, "a")
    # One object with two names.
    q = p
    q.move(5)
    show(p)
    r = make(3)
    r = Point(4, "new")
    show(r)


def results() -> None:
    a = Point(1, "one")
    b = Point(2, "two")
    # What a method gives is the object itself.
    a.me().x = 7
    a.farther(b).move(10)
    print("results", a.x)
    d = b.farther(a)
    d.x += 1
    print("results", a.x)


def readonly_names() -> None:
    p = Point(4, "p")
    q = seen(p)
    # A name that may not change the object sees the change.
    p.x = 6
    print("readonly_names", q.x)
    print("readonly_names", look(q))


def new_objects() -> None:
    show(Point(3, "gone after the call"))
    print("new_objects", look(Point(4, "looked at")))
    print("new_objects", Point(5, "asked").twice())
    # `d` keeps the object, which has no name of its own. It does not end with the statement, so the
    # warning is wrong.
    d = Point(6, "three, long enough for the heap").me()  # tpyc: warning(/the temporary is/)
    d.x += 1
    show(d)


def main() -> None:
    first()
    results()
    readonly_names()
    new_objects()
    p = Point(1, "p")
    # The two parameters are one object, and then two.
    print("both", both(p, p))
    print("both", both(p, Point(2, "q")))
    rebind()
    loops()
    jumps()
    order()
    same_names()


main()
