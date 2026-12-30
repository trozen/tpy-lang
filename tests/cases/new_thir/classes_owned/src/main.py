# Objects that are handed over: `Own[P]` parameters and results. Nothing is copied here, so there is
# no warning but that a parameter is only read; each object is changed after it was handed over.
from tpy import *


class P:
    n: int32
    name: str

    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name

    def bump(self, by: int32) -> int32:
        self.n += by
        return self.n

    # The warning is right: `other` is changed and read, and ends here.
    def eat(self, other: Own["P"]) -> int32:  # tpyc: warning(/never consumed/)
        other.n += self.n
        return other.n

    def made(self) -> Own["P"]:
        return P(self.n + 1, self.name)


def take(p: Own[P]) -> Own[P]:
    p.n += 1
    return p


def twice(p: Own[P]) -> Own[P]:
    return take(take(p))


def same(p: P) -> P:
    return p


def seven() -> int32:
    print("seven", "seven")
    return 7


def later(p: Own[P], k: int32) -> Own[P]:
    p.n += k
    return p


def another_name(p: Own[P]) -> Own[P]:
    # The object goes out through the second name.
    q = p
    q.n += 1
    return q


def local() -> Own[P]:
    a = P(1, "a, long enough for the heap")
    b = a
    b.n = 3
    return b


def two_ways(c: bool) -> Own[P]:
    a = P(1, "a")
    if c:
        b = a
        b.n = 3
        # Another name for the same object goes out in each branch.
        return b
    return a


def replaced(c: bool) -> Own[P]:
    q = P(1, "first")
    if c:
        q = P(2, "second")
    # One of two objects is changed and given.
    q.n += 10
    return q


def in_a_branch(c: bool) -> Own[P]:
    if c:
        q = P(8, "made in the branch, long enough for the heap")
    else:
        return P(2, "none")
    q.n += 1
    return q


def show(p: P) -> None:
    print("show", p.n)
    print("show", p.name)


def main() -> None:
    a = P(1, "given, long enough for the heap")
    # The object goes in and out again: nobody has the first name any longer.
    b = take(a)
    b.n += 1
    show(b)
    c = twice(b)
    c.name = "changed"
    show(c)
    show(take(P(5, "new")))
    # The object is made before the call beside it runs.
    d = later(P(seven(), "d"), seven())
    d.n += 1
    show(d)
    show(another_name(d))
    show(local())
    # In a loop each round hands over an object of its own.
    for i in range(2):
        show(two_ways(i == 1))
        show(replaced(i == 1))
        show(in_a_branch(i == 1))
        e = take(P(i, "a round"))
        f = e
        f.n += 1
        show(e)
    g = P(3, "g")
    # A method that takes a new object, and one that another method makes.
    print("eat", g.eat(P(4, "eaten")))
    g.n = 30
    print("eat", g.eat(g.made().made()))
    # What it gives is changed and then gone.
    print("take", take(g).bump(5))


main()
