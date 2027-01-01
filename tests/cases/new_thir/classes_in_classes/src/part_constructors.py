# Constructors that set a field with an object after other statements. The field starts as a
# placeholder: no `__init__` runs for it, so what is printed stays in the order of the source.
from tpy import *
from parts import Point, long, show


class Loud:
    n: int
    k: int32

    def __init__(self, n: int) -> None:
        print("Loud", n)
        self.n = n
        self.k = 3


class Late:
    first: Loud
    n: int
    second: Loud
    name: str
    third: Loud

    def __init__(self, n: int) -> None:
        self.first = Loud(n)
        # Of the new object only what is set already is read, also inside of `first`.
        self.n = self.first.n + self.first.k
        self.second = Loud(self.first.n * 10 + self.n)
        self.name = "late"
        print("Late", self.name)
        # The first statement before it ends the list.
        self.third = Loud(self.second.n + 1)


class Around:
    late: Late
    p: Point

    def __init__(self, n: int) -> None:
        # `late` is a placeholder with placeholders in it.
        print("Around", n)
        self.late = Late(n)
        self.late.third = Loud(6)
        self.p = Point(n, long("around"))


class Ways:
    a: Point
    n: int32
    b: Point
    text: str

    def __init__(self, n: int) -> None:
        # `n`, which stands between `a` and `b`, gets its value last. That does not end the list.
        self.a = Point(n, long("a"))
        self.b = Point(n + 1, self.a.name)
        self.text = self.b.name
        self.a.name = "changed"
        for i in range(2):
            # In a loop, after the field has an object.
            self.b = Point(self.b.x + i + 1, self.text + "!")
        if n > 5:
            self.a = Point(self.a.x * 2, long("another"))
        self.n = 4

    def sum(self) -> int:
        return self.a.x + self.b.x + self.n


class Used:
    a: Point
    b: Point
    x: int

    def __init__(self, given: Point) -> None:
        self.a = Point(given.x, given.name)
        # A method that is called on a part: only that one is in its hands.
        self.b = Point(self.a.move(5).x, long("b"))
        self.x = self.a.x + self.b.x


def constructors() -> None:
    a = Around(1)
    a.late.second.n += 1
    print("late", a.late.first.n)
    print("late", a.late.second.n)
    print("late", a.late.third.n)
    print("late", a.late.third.k)
    print("late", a.late.n)
    show(a.p)
    w = Ways(3)
    show(w.a)
    show(w.b)
    print("ways", w.sum())
    show(Ways(7).a)
    given = Point(2, "given")
    u = Used(given)
    u.a.name = "of its own"
    show(given)
    show(u.a)
    show(u.b)
    print("used", u.x)
