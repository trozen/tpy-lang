# In functions: a name that outlives the loop, and gets a new object in each round.
from tpy import *
from fixtures import Pair, Point, long, make, same, show


def by_for(k: int) -> None:
    p = Point(0, "none")
    for i in range(k):
        # One place for the objects of all rounds; the text of the old one is read before.
        p = Point(p.n + i, p.name + ".")
        q = p
        q.n += 1
    p.n += 1
    show(p)


def by_while(k: int) -> None:
    n = 0
    p = Point(100, "before")
    while p.n > k:
        p = Point(p.n // 2, long("while"))
        n += 1
        if n > 5:
            break
    p.name += "!"
    show(p)


def by_a_branch(k: int) -> None:
    p = Point(1, "before the loop")
    for i in range(k):
        if i % 2 == 1:
            p = Point(i, long("odd"))
        # Changed in rounds that have no new object, too.
        p.n += 10
    show(p)


def by_the_condition(k: int) -> None:
    n = 0
    # A new object in the condition, which every round makes again.
    while Point(n, long("condition")).last(1) < k:
        n += 1
    print("condition", n)


def nested(k: int) -> None:
    out = Point(0, "out")
    for i in range(k):
        # `p` lives in the outer loop, its new objects are made in the inner one.
        p = Point(i, "inner")
        for j in range(3):
            p = Point(p.n + j, p.name + "+")
            if j == i:
                continue
            p.n += 100
        out = same(p)  # tpyc: warning(/'out' will not keep the object/)
        out.n += 1
    show(out)


def parts(k: int) -> None:
    x = Point(0, "none")
    y = Point(0, "none")
    for i in range(k):
        # A name for a part of the object, and one for what a call gives of it.
        o = Pair(i)
        x = o.a  # tpyc: warning(/'x' will not keep the object/)
        x.n += 1
        o = make(i + 10)
        y = o.first()  # tpyc: warning(/'y' will not keep the object/)
        y.name = "changed"
    show(x)
    show(y)


def texts(k: int) -> None:
    p = Point(0, long("text"))
    s = p.name
    for i in range(k):
        # `s` is a text of the object that goes.
        s = p.name
        p = Point(i, long("new text"))
        print("texts", s)
    p.name = "changed"
    print("texts", s)


def fields(o: Pair, k: int) -> None:
    for i in range(k):
        # The place is a field here: no object without a name is left.
        o.a = Point(o.a.n + i, o.b.name)
        o.b = Point(i, o.a.name + ".")
    show(o.a)
    show(o.b)


def functions() -> None:
    by_for(3)
    by_for(0)
    by_while(20)
    by_a_branch(4)
    by_the_condition(20)
    nested(3)
    parts(2)
    texts(2)
    o = Pair(5)
    fields(o, 2)
    print("last", o.a.last(3))
    print("last", o.b.last(0))
    show(o.b)
