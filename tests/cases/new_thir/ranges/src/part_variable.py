# The variable of a loop over numbers: changed in the body, read after the loop, used by
# another loop, a parameter.
from tpy import *


def changed(n: int32):
    """Neither the variable nor `n` changes where the loop goes."""
    print(1100)
    for i in range(n):
        n = 1
        i += 10
        print(i)
    print(n)


def read_after(n: int32) -> int32:
    i = -1
    for i in range(n):
        pass
    # The last number, not the one after it; without a round what it was.
    return i


def first_named_by_the_loop() -> int32:
    for i in range(3):
        last = i
    return i * 10 + last


def by_itself(i: int32):
    """The loop goes by what the variable was before."""
    print(1200)
    for i in range(i):
        print(i)
    print(i)
    k = 4
    for k in range(k, k + 3):
        print(k)
    print(k)


def one_name_twice():
    print(1300)
    for i in range(2):
        print(i)
    for i in range(5, 7):
        print(i)


def one_inside_the_other(n: int32):
    print(1400)
    for i in range(n):
        for i in range(i, 4):
            print(i)
        print(i)


def nested(n: int32) -> int32:
    total = 0
    for i in range(n):
        for j in range(i):
            for k in range(j, n, 2):
                total += i * 100 + j * 10 + k
    return total


def changed_in_a_branch(n: int32):
    print(1500)
    for i in range(n):
        if i == 1:
            i = 7
        print(i)


def widened_by_its_body(n: int32, big: int64) -> int64:
    total: int64 = 0
    for i in range(n):  # counts in int32, and `i = big` makes the variable an int64
        total += i
        i = big
        total += i
    return total


def variable():
    changed(3)
    print(read_after(4))
    print(read_after(0))
    print(first_named_by_the_loop())
    by_itself(3)
    one_name_twice()
    one_inside_the_other(3)
    print(nested(4))
    changed_in_a_branch(3)
    print(widened_by_its_body(3, 5000000000))
