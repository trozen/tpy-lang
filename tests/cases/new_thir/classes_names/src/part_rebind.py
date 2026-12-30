# Names that refer to one object after another, and objects that are made in a branch only.
from tpy import *
from fixtures import P, same


def one() -> None:
    q = P(1, "first")
    r = q
    # `r` keeps the first object.
    q = P(2, "second")
    r.n = 5
    print("one", q.n)
    print("one", r.n)


def swap() -> None:
    a = P(1, "a")
    b = P(2, "b")
    # Three names for two objects.
    t = a
    a = b
    b = t
    a.n += 100
    print("swap", a.n)
    print("swap", b.n)
    print("swap", t.n)


def choose(c: bool) -> None:
    a = P(1, "a")
    b = P(2, "b")
    if c:
        q = a
    else:
        q = b
    # It changes the one of the two that `q` got.
    q.n = 50
    print("choose", a.n)
    print("choose", b.n)


def maybe(c: bool, a: P) -> None:
    q = a
    # The object lives on after the branch it is made in.
    if c:
        q = P(2, "new, long enough for the heap")
    q.n += 1
    print("maybe", q.n)
    print("maybe", q.name)


def either(c: bool) -> None:
    if c:
        q = P(3, "yes, long enough for the heap")
    else:
        q = P(4, "no")
    # Each branch makes the object that lives on.
    r = q
    r.n += 1
    print("either", q.bump(1))


def readonly_name(a: readonly[P], c: bool) -> None:
    q = a
    # The name may not change what it refers to, but refer to another object.
    if c:
        q = P(9, "nine")
    print("readonly_name", q.twice())


def third(a: P, c: bool) -> int32:
    q = a
    r = q
    if c:
        r = P(9, "nine")
    # `q` and `a` are still one object.
    q.n = 3
    return r.n + a.n


def lent_twice() -> None:
    # Both objects are there as long as `d`, the warnings are wrong.
    d = same(P(3, "three, long enough for the heap"))  # tpyc: warning(/the temporary is/)
    d.n += 1
    if d.n == 4:
        d = same(P(5, "five, long enough for the heap"))  # tpyc: warning(/the temporary is/)
    d.n += 1
    print("lent_twice", d.n)
    print("lent_twice", d.name)


def rebind() -> None:
    one()
    swap()
    choose(True)
    choose(False)
    p = P(7, "given")
    maybe(True, p)
    maybe(False, p)
    print("rebind", p.n)
    either(True)
    either(False)
    readonly_name(p, True)
    readonly_name(p, False)
    print("rebind", third(P(1, "x"), True))
    print("rebind", third(P(1, "x"), False))
    lent_twice()
