# `shapes.Point(1)`: a class that is named by way of its module makes an object, also under the
# other name of a module and in a package. Each object is changed after it was passed on.
import figures
import figures.lines
import shapes
import shapes as sh
from figures import lines
from tpy import *


class Holder:
    p: shapes.Point

    def __init__(self, x: int32) -> None:
        # In a constructor, for a field.
        self.p = shapes.Point(x, y=2)

    def renew(self, x: int32) -> shapes.Point:
        # In a method.
        self.p = sh.Point(y=x, x=5)
        return self.p


def made(x: int32) -> Own[shapes.Point]:
    return shapes.Point(x)


def moved(p: shapes.Point) -> sh.Point:
    p.move(10)
    return shapes.same(p)


def function() -> None:
    p = shapes.Point(1)
    q: shapes.Point = p
    q.x += 1
    print("function:", p.x)
    # As an argument.
    r = moved(sh.Point(3, 4)).x
    print("function:", r)
    # Both names of the module mean one class.
    p = made(6)
    q = moved(p)
    q.y = 9
    print("function:", p.x)
    print("function:", p.y)


def package() -> None:
    f = figures.Frame(1)
    g = f
    g.size += 1
    print("package:", f.size)
    a = figures.lines.Line(3)
    b = a
    b.length += 1
    print("package:", a.length)
    c = lines.Line(length=7).longer(2)
    c.length += 1
    print("package:", c.length)


def method() -> None:
    h = Holder(3)
    p = h.p
    p.move(1)
    print("method:", h.p.x)
    print("method:", h.p.y)
    q = h.renew(8)
    q.move(1)
    print("method:", h.p.x)
    print("method:", h.p.y)


# In module code.
at = shapes.Point(20)
also = at
also.move(2)
print("module:", at.x)
for i in range(2):
    at = sh.Point(i, y=i + 5)
    at.move(1)
    print("module:", at.x)
    print("module:", at.y)
print("module:", also.x)
function()
package()
method()
