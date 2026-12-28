# Loops over numbers of the type `int`.
from tpy import *

from fixtures import large, say


def bounds(a: int, b: int):
    print(100)
    for i in range(b - a):
        print(i)
    for j in range(a, b):
        print(j)
    for k in range(large(0), 100000000000000000003):
        print(k)
    for low in range(-9223372036854775809, -9223372036854775806):
        print(low)
    for none in range(b, a):
        print(none)


def steps(a: int, b: int, c: int):
    print(200)
    for i in range(b, a, -1):
        print(i)
    for j in range(a, b, 2):
        print(j)
    for k in range(b, a, -2):
        print(k)
    for m in range(a, b, c):
        print(m)
    for n in range(b, a, -c):
        print(n)
    for wide in range(a, a + large(0) * 3, 100000000000000000000):
        print(wide)
    for none in range(a, b, -c):
        print(none)


def order(k: int32):
    print(300)
    # Each runs once, before the first round.
    for i in range(say(large(1)), say(large(6)), say(k)):
        print(i)


def bound_changed_in_the_body(n: int) -> int:
    all: int = 0
    # The loop still goes to the first `n`.
    for i in range(n - 3, n):
        n -= 2
        all = all * 3 + i
    for j in range(n, n + 3):
        n += 2
        all = all * 3 + j
    return all + n


def all_bounds_changed_in_the_body(n: int):
    print(350)
    for i in range(n, n * 3, n):
        n += 1
        print(i)
    print(n)


def variable_changed_in_the_body(n: int):
    print(400)
    for i in range(n, n + 3):
        i = i * 10
        print(i)
    # It is stored to once, from a variable that stays the same.
    for j in range(n - 3, n):
        j = n
        print(j)


def variable_after_the_loop(n: int):
    print(500)
    i: int = 7
    b = i
    for i in range(n, n + 3):
        pass
    print(i)
    # `b` is what `i` was before the loop.
    print(b)
    for i in range(n, n):
        pass
    print(i)


def parameter(i: int, n: int) -> int:
    before = i
    for i in range(n, n + 2):
        print(i)
    return i - before


def views(n: int) -> int:
    all: int = 0
    for i in range(n, n + 5):
        b = i
        if b % 2 == 1:
            continue
        # `b` looks at `i`, which goes on only after the body.
        all = all * 3 + b
        if i > n + 3:
            break
    last = n
    for j in range(n, n + 3):
        c = j
        j += 1
        all = all * 3 + c + j
        last = c
    return all - last


def nested(n: int) -> int:
    for i in range(n, n + 3):
        for j in range(i, i + 3):
            for k in range(2):
                if i * 2 + k == j + n + 2:
                    return j
    return n


def of_uint8(a: uint8, b: uint8):
    print(600)
    # No uint8 is -1, so the numbers are `int`.
    for i in range(a, b, -1):
        print(i)


def loops():
    bounds(3, 6)
    steps(large(0), large(5), 2)
    order(2)
    print(bound_changed_in_the_body(large(3)))
    all_bounds_changed_in_the_body(large(0))
    variable_changed_in_the_body(large(0))
    variable_after_the_loop(large(0))
    print(parameter(large(0), large(9)))
    print(views(large(0)))
    print(nested(large(0)))
    of_uint8(3, 0)
