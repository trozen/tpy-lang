# A loop over numbers of the type `int` counts in its variable, if nothing else stores to that one:
# the next round needs the number, though no line of the program reads it.
from tpy import *


class Sum:
    last: int

    def __init__(self) -> None:
        self.last = 0


def in_its_variable(s: Sum, n: int) -> None:
    for i in range(n, n + 3):
        # Stays a copy, or the loop would go on from another number.
        s.last = i
        print(s.last)


def with_a_step(s: Sum, n: int) -> int32:
    rounds = 0
    for i in range(n, n * 4, n):
        s.last = i
        rounds += 1
    return rounds


def leaves(s: Sum, n: int) -> None:
    for i in range(n, n + 3):
        # No next round comes, so nobody adds to `i` any more.
        s.last = i
        break


def apart(s: Sum, n: int) -> None:
    for i in range(n, n + 3):
        # The loop has a counter of its own, as the body stores to `i`.
        s.last = i
        i = n * 2
        print(s.last + i)


def last_round(n: int) -> int:
    found: int = 0
    for i in range(n, n + 5):
        found = i
        if i % 3 == 0:
            break
    return found


def counters():
    print("counters")
    s = Sum()
    n: int = 10 ** 20
    in_its_variable(s, n)
    print(with_a_step(s, n))
    print(s.last)
    leaves(s, n)
    print(s.last)
    apart(s, n)
    print(last_round(n))
