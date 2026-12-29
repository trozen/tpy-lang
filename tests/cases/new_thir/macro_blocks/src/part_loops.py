# Loops in a macro and around one, each with its own `break` and `continue`.
from tpy import *
from bm import clamp, count, halved, show


def around(n: int32):
    for i in range(n):
        if i == 1:
            # Of the loop around the call.
            continue
        if i == 3:
            break
        count(i + 4)
        show(i)


def with_a_while(n: int32) -> int32:
    k = 0
    while True:
        k += 1
        # A new variable in each round.
        clamp(k)
        if k == n:
            return halved(k)


def halvings(n: int32) -> int32:
    return halved(n)


def loops():
    print("loops")
    count(1)
    count(9)
    around(5)
    print(with_a_while(9))
    print(halvings(1000))
