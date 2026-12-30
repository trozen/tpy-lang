# Loops that make objects and are left, or go on, in the middle of a round; branches that make them;
# a chained assignment; a method that calls itself.
from tpy import *
from fixtures import P, noisy, same


def left() -> None:
    a = P(0, "a")
    for i in range(5):
        p = P(i, "a round, long enough for the heap")
        if i == 1:
            # The object of this round is gone here.
            continue
        # The object does not end with the statement, so the warning is wrong.
        q = same(P(i * 10, "lent, long enough for the heap"))  # tpyc: warning(/the temporary is/)
        q.n += p.n
        if i == 3:
            # Both are gone here.
            break
        a.n += q.n
    print("left", a.n)


def inner() -> None:
    total = P(0, "total")
    for i in range(3):
        k = 0
        while True:
            p = P(k, "inner, long enough for the heap")
            p.n += i
            if p.n > 2:
                # Only the inner loop ends.
                break
            total.n += p.n
            k += 1
    print("inner", total.n)


def branches(k: int32, a: P) -> None:
    q = a
    if k == 0:
        q = P(10, "zero, long enough for the heap")
    # The object of the condition is made only if the first branch is not taken.
    elif noisy(P(k, "asked")).bump(1) == 2:
        q = P(20, "one, long enough for the heap")
    else:
        q.n += 5
    q.n += 1
    print("branches", q.n)
    print("branches", q.name)
    print("branches", a.n)


def chained() -> None:
    # One object for both names.
    a = b = P(1, "both, long enough for the heap")
    a.n += 5
    b.name += "!"
    print("chained", b.n)
    print("chained", a.name)


def jumps() -> None:
    left()
    inner()
    b = P(1, "b")
    branches(0, b)
    branches(1, b)
    branches(2, b)
    chained()
    p = P(1, "p")
    q = p
    print("down", p.down(3))
    print("down", q.n)
