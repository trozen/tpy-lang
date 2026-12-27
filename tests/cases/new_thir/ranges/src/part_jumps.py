# `break`, `continue` and `return` in loops over numbers and in `while`.
from tpy import *


def in_a_for(n: int32) -> int32:
    total = 0
    for i in range(n):
        # The loop goes on counting after a `continue`.
        if i == 2:
            continue
        if i > 5:
            break
        total += i
    return total


def with_a_changed_variable(n: int32):
    print(2100)
    for i in range(n):
        i *= 2
        if i == 2:
            continue
        if i > 5:
            break
        print(i)


def in_a_while(n: int32) -> int32:
    while n < 100:
        n += 1
        if n == 5:
            continue
        if n > 7:
            break
        print(n)
    return n


def only_the_inner(n: int32):
    print(2200)
    for i in range(n):
        for j in range(n):
            if j > i:
                break
            if j == 1:
                continue
            print(i * 10 + j)
        while True:
            i += 1
            if i > 2:
                break
        print(i)


def found(n: int32, x: int32) -> int32:
    for i in range(n):
        if i * i >= x:
            return i
    return -1


def ends_by_a_break(n: int32) -> int32:
    """What follows such a loop runs."""
    while True:
        n += 3
        if n > 10:
            break
    return n


def read_after_a_break(n: int32) -> int32:
    k = -1
    for k in range(n):
        if k == 2:
            break
    return k


def set_before_the_break(n: int32) -> int32:
    # `x` is set first in the loop, and lives outside of it.
    while True:
        x = n * 2
        if x > 9:
            break
        n += 1
    return x


def nothing_runs_after_a_jump(n: int32):
    for i in range(n):
        if i == 1:
            continue
            print(2301)
        print(i)
        if i == 2:
            break
            print(2302)


def never_ends_by_itself(n: int32) -> int32:
    # The `break` belongs to the inner loop: nothing comes after the outer one.
    while True:
        for i in range(n):
            if i > 3:
                break
            n += 1
        if n > 9:
            return n
        n += 1


def jumps():
    print(in_a_for(9))
    with_a_changed_variable(9)
    print(in_a_while(3))
    only_the_inner(3)
    print(found(10, 20))
    print(found(3, 20))
    print(ends_by_a_break(1))
    print(read_after_a_break(9))
    print(read_after_a_break(0))
    print(set_before_the_break(1))
    nothing_runs_after_a_jump(9)
    print(never_ends_by_itself(1))
