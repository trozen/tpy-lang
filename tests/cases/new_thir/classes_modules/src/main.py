# Classes of other modules: one that only needs itself, one whose methods work with the first, and
# two whose modules import each other. Every object is changed in one module and read in another.
from tpy import *
from cars import Car, same, where
from left import Left, twice
from right import Right
from shapes import origin


# The same name as in `shapes`.
class Point:
    x: str

    def __init__(self, x: str) -> None:
        self.x = x


def used() -> None:
    # No name of `shapes` stands here, only an object of its class.
    w = where(4)
    w.x += 1
    v = same(w)
    v.move(2).move(3)
    print("shapes", w.x)
    c = Car(w)
    # A method in `cars` changes an object of the class in `shapes`.
    c.go(w)
    print("cars", c.pos)
    print("cars", w.x)
    print("cars", c.where().move(1).x)
    o = origin()
    o.x -= 1
    print("origin", same(o).x)
    # The class of this file.
    print("Point", Point("a text").x)


def each_other() -> None:
    p = Left(1)
    r = Right(2, "right")
    # Each changes the object of the other module.
    p.eat(r)
    r.eat(p)
    print("left", p.n)
    print("right", r.n)
    q = p.more(r)
    q.n += 1
    print("left", twice(q))
    print("right", r.n)
    print("right", q.name)


def main() -> None:
    used()
    each_other()


main()
