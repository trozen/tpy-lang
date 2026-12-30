# What runs first where a call changes an object that the same statement reads.
from tpy import *
from fixtures import P, noisy, same, say


def two(a: P, b: P) -> None:
    print("two", a.name)
    print("two", b.name)


def less(a: P, b: P) -> bool:
    return a.n < b.n


def ten(a: P, k: int32) -> int32:
    return a.n * 10 + k


def hundred(p: P) -> int32:
    p.n = 100
    return 1


def second(a: P, b: P) -> P:
    return b


def right_side(c: bool, p: P) -> None:
    # What the right side needs is made and kept only where it runs.
    found = c and noisy(p).bump(1) + noisy(P(p.n, "right")).bump(p.bump(1)) > 3
    print("right_side", found)
    print("right_side", p.n)


def order() -> None:
    # `noisy` prints, so the first call is done before the second object is made.
    two(noisy(P(1, "one, long enough for the heap")), noisy(P(2, "two, long enough for the heap")))
    # The object is there until the call that uses it, after `say` ran for the second argument.
    n = ten(same(P(say(1), "a")), say(2))
    print("order", n)
    n = same(P(say(3), "b")).bump(say(4))
    print("order", n)
    p = P(4, "p")
    # Two calls that change the one object, in their order.
    print("order", p.bump(1) * 100 + p.bump(1))
    print("order", ten(p, p.bump(1)))
    # The value on the right is worked out before the object on the left is found.
    noisy(p).n = p.bump(1) + p.n
    print("order", p.n)
    p.n += hundred(p)
    print("order", p.n)
    same(p).n += 1
    q = p
    p.rename("changed").n = p.n + 4
    show_both(p, q)
    # What is worked out first of the place on the left runs once.
    second(noisy(p), noisy(P(6, "6"))).n = 7
    second(noisy(P(8, "8")), noisy(p)).n = 9
    print("order", q.n)
    i = 0
    # Objects that are made again whenever the condition is asked.
    while less(noisy(P(i, "i")), noisy(P(1, "1"))):
        i += 1
    if i > 5 and less(noisy(P(i, "never")), p):
        print("order", i)
    right_side(True, P(1, "p"))
    right_side(False, P(1, "p"))


def show_both(p: P, q: P) -> None:
    print("show_both", p.n)
    print("show_both", q.n)
    print("show_both", q.label())
