# Fields that hold objects of other classes. A name for such an object is a name for a part of the
# object around it: each change is made through one name and read through another.
from tpy import *
from parts import Box, Lid, Point, long, show
from part_constructors import constructors
import part_hidden
from part_texts import texts


class Line:
    a: Point
    width: int
    b: Point

    def __init__(self, x: int, name: str) -> None:
        self.a = Point(x, name)
        self.width = 1
        # It reads what is in the object that the field before it has.
        self.b = Point(self.a.x + self.width, self.a.name + ", the end")

    def start(self) -> Point:
        return self.a

    def swap(self) -> None:
        # Method: the old `a` is read after the field has the new one.
        x = self.a.x
        name = self.a.name
        self.a = Point(self.b.x, self.b.name)
        self.b = Point(x, name)


class Frame:
    line: Line
    corner: Point

    def __init__(self, corner: Own[Point]) -> None:
        self.line = Line(100, long("top"))
        # Constructor: an object that is handed over, and a change of one in another.
        self.corner = corner
        self.line.a.x += 1
        self.corner.x += 1


def make(x: int) -> Own[Line]:
    return Line(x, long("made"))


def end(x: int) -> Own[Point]:
    # A part of an object that nobody else has.
    return make(x).b


def longer(a: Point, b: Line) -> Point:
    if a.x > b.a.x:
        return a
    return b.a


def names() -> None:
    line = Line(1, long("a"))
    p = line.a
    p.x = 5
    show(line.a)
    line.a.move(2).x += 10
    show(p)
    line.start().name += "!"
    show(line.a)
    # The result may be in either argument.
    q = longer(line.b, line)
    q.x = 50
    show(line.a)
    # Sema's warning is wrong here: the new object lives as long as `r` (TODO.md "Left over from
    # objects in fields and loops").
    r = longer(Point(1000, "new"), line)  # tpyc: warning(/Result borrows from temp/)
    r.x += 1
    show(r)


def stores() -> None:
    line = Line(1, long("a"))
    line.swap()
    show(line.a)
    # A part of an object that is there for this statement only is moved out of it.
    line.a = make(20).b
    line.a.x += 1
    show(line.a)
    # An object that nobody needs any longer goes into the field.
    p = Point(30, long("own"))
    line.b = p
    line.b.x += 1
    show(line.b)
    q = end(40)
    q.x += 1
    show(q)
    show(make(60).a)


def lighter(lid: Lid) -> None:
    at = lid.at
    at.x -= 5
    lid.weight /= 2


def deep() -> None:
    f = Frame(Point(7, long("corner")))
    f.line.b.x += 1
    b = f.line.b
    b.name = long("changed")
    show(f.line.a)
    show(f.line.b)
    show(f.corner)
    # Classes of another module, one in the other.
    box = Box("tag")
    lighter(box.lid)
    show(box.lid.at)
    box.lid = Lid(long("another lid"))
    show(box.lid.at)
    print("weight", box.lid.weight)


# Code of a module: a name for a part of an object that functions can reach, too.
whole = Line(1, long("of the module"))
part = whole.a


def change() -> None:
    whole.a.x += 1
    part.x += 1


def of_module() -> Point:
    return whole.a


def look() -> None:
    # The text is one of an object that the call gives.
    s = of_module().name
    whole.a.name = "changed"
    print("look", s)


change()
show(whole.a)
look()
part.name = "renamed"
show(whole.a)
names()
stores()
deep()
texts()
constructors()
part_hidden.main()
