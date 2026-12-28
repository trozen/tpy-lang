# A second name for an `int`, of which one of the two changes later.
from tpy import *

from fixtures import large


def of_a_parameter(n: int) -> int:
    b = n
    return b * b


def of_a_changed_parameter(n: int) -> int:
    b = n
    n += 1
    return b * 10 + n


def changed_itself(n: int) -> int:
    b = n
    b += 1
    return b - n


def of_a_local(k: int32) -> int:
    a = large(k)
    b = a
    c = b
    return a + b + c


def of_a_changed_local(k: int32) -> int:
    a = large(k)
    b = a
    a = large(k + 1)
    a = a * 2
    return b


def changed_in_one_branch(k: int32) -> int:
    a = large(k)
    b = a
    if k > 1:
        a = large(k * 2)
    return a - b


def bound_in_two_branches(n: int, k: int32) -> int:
    a = large(k)
    if k > 1:
        b = a
    else:
        b = n
    return b


def in_a_loop(k: int32) -> int:
    all: int = 0
    for i in range(k):
        # Another one in each round.
        a = large(i)
        b = a
        all = all + b
    return all


def kept_over_a_round(k: int32) -> int:
    last: int = 0
    all: int = 0
    for i in range(k):
        a = large(i)
        all = all * 2 + last
        last = a
    return all


def used_after_the_loop(k: int32) -> int:
    i = 0
    while True:
        a = large(i)
        b = a
        i += 1
        if i > k:
            break
    return a + b


def of_an_outer_one(k: int32) -> int:
    a = large(k)
    all: int = 0
    for i in range(k):
        if i > 0:
            b = a
            all += b
    return all


def changed_before_in_the_round(k: int32) -> int:
    r = large(k)
    all: int = 0
    for i in range(k):
        # `r` is another one in each round, but not while `x` lives.
        r = r * 3
        x = r
        all = all * 7 + x
    return all


def changed_after_in_the_round(k: int32) -> int:
    r = large(k)
    all: int = 0
    for i in range(k):
        x = r
        r = r * 3
        all = all * 7 + x
    return all


def changed_when_it_is_gone(k: int32) -> int:
    r = large(k)
    all: int = 0
    for i in range(k):
        if i != 1:
            x = r
            all = all * 7 + x
        r = r * 3
    return all


def changed_further_in(k: int32) -> int:
    r = large(k)
    x = r
    all: int = 0
    for i in range(k):
        all = all * 7 + x
        if i > 0:
            r = r * 3
    return all + r


def swapped(a: int, b: int) -> int:
    for i in range(3):
        c = a
        a = b
        b = c
    return a * 7 + b


def fibonacci(k: int32) -> int:
    a: int = 0
    b: int = 1
    for i in range(k):
        c = a + b
        a = b
        b = c
    return a


def second_names():
    print(of_a_parameter(large(1)))
    print(of_a_changed_parameter(large(1)))
    print(changed_itself(large(1)))
    print(of_a_local(2))
    print(of_a_changed_local(2))
    print(changed_in_one_branch(1))
    print(changed_in_one_branch(2))
    print(bound_in_two_branches(5, 1))
    print(bound_in_two_branches(5, 2))
    print(in_a_loop(3))
    print(kept_over_a_round(4))
    print(used_after_the_loop(3))
    print(of_an_outer_one(3))
    print(changed_before_in_the_round(3))
    print(changed_after_in_the_round(3))
    print(changed_when_it_is_gone(3))
    print(changed_further_in(3))
    print(swapped(large(1), large(2)))
    print(fibonacci(120))
