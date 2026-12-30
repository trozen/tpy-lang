# Names that belong to the body of a loop: each round has an object of its own.
from tpy import *
from fixtures import P, noisy, same


def rounds() -> None:
    total = 0
    for i in range(3):
        q = P(i, "a")
        # The second name is new in each round, too.
        r = q
        r.n += 1
        total += q.n
    print("rounds", total)


def in_a_branch() -> None:
    k = 0
    while k < 3:
        t = P(k, "always, long enough for the heap")
        u = t
        if k == 1:
            # Only one of the two names gets the other object.
            t = P(50, "sometimes, long enough for the heap")
        t.n += 1
        print("in_a_branch", t.n)
        print("in_a_branch", u.n)
        print("in_a_branch", t.name)
        k += 1


def lent() -> None:
    for i in range(2):
        # The object is there for the whole round, the warning is wrong.
        d = same(P(i, "lent, long enough for the heap"))  # tpyc: warning(/the temporary is/)
        d.n += 10
        print("lent", d.n)


def outside(a: P) -> None:
    # The object is made before the loop, which changes it.
    b = P(0, "b")
    for i in range(3):
        c = a
        if i == 1:
            c = b
        c.n += 1
    print("outside", a.n)
    print("outside", b.n)


def bounds(p: P) -> None:
    total = 0
    # Both ends are worked out once, in their order, before the loop changes the object.
    for i in range(noisy(p).bump(1), noisy(P(9, "end")).bump(p.bump(1))):
        p.n = 0
        total += i
    for i in range(p.n + 2):
        p.n = 50
        total += 100
    print("bounds", total)
    print("bounds", p.n)


def loops() -> None:
    rounds()
    in_a_branch()
    lent()
    outside(P(5, "a"))
    bounds(P(1, "p"))
