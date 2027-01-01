# Texts of an object that is in another one: what looks at one while it changes has a copy of its
# own, and one that is still needed is not moved away.
from tpy import *
from parts import Point, long, show


class Pair:
    a: Point
    b: Point

    def __init__(self, name: str) -> None:
        self.a = Point(1, long(name))
        self.b = Point(2, long(name + " b"))

    def first(self) -> Point:
        return self.a


def rename(p: Pair) -> None:
    p.a.name = long("renamed")


def replaced(p: Pair) -> None:
    s = p.a.name
    # The whole object with the text goes.
    p.a = Point(3, long("replaced"))
    print("replaced", s)
    print("replaced", p.a.name)


def by_a_call(p: Pair) -> None:
    s = p.a.name
    t = p.b.name
    rename(p)
    print("by_a_call", s)
    print("by_a_call", t)


def by_a_result() -> None:
    p = Pair("result")
    x = p.first()
    s = x.name
    p.a.name = long("changed")
    print("by_a_result", s)


def given_away() -> Own[Pair]:
    p = Pair("given away")
    d = Point(1, "")
    # `p` goes out whole, so its text stays; that of `q` can go.
    d.name = p.a.name
    print("given_away", d.name)
    q = Pair("moved")
    d.name = q.a.name
    print("given_away", d.name)
    return p


def handed_over(p: Pair, own: Own[Pair]) -> str:  # tpyc: warning(/never consumed/)
    s = own.a.name
    print("handed_over", p.a.name)
    return s


def outlives(c: bool) -> None:
    x = Point(0, "none")
    if c:
        # Its place is outside the `if`: a name for a part of it is read there.
        p = Pair("outlives")
        x = p.a
    x.x += 1
    print("outlives", x.name)


def noisy(p: Pair) -> Pair:
    print("noisy", p.a.x)
    return p


def one() -> int:
    print("one", 1)
    return 1


def say(p: Point, k: int) -> None:
    print("say", p.name)
    print("say", k)


def texts() -> None:
    p = Pair("first")
    replaced(p)
    by_a_call(p)
    by_a_result()
    show(given_away().a)
    q = Pair("two names")
    s = handed_over(p, q)
    print("texts", s)
    outlives(True)
    # The new object is there until `say` is done.
    say(noisy(Pair("new")).a, one())
