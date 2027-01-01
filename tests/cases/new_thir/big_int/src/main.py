# `int` without a limit. This file: a variable of the module that changes while its value is in
# use, above 2**64 as a smaller number stands in the variable itself, where nothing is freed.
from tpy import *
from part_constants import constants
from part_conversions import conversions
from part_float_order import float_order
from part_locals import second_names
from part_loops import loops
from part_operators import operators
from part_parameters import parameters

G: int = 100000000000000000000
# Beside G: nothing that changes G changes it.
H: int = 700000000000000000000
K: int32 = 5


def add(n: int) -> int:
    global G
    G += n
    return n


def replaced(n: int) -> int:
    """Its parameter is in use after the variable got another value."""
    global G
    G = 5
    G = 200000000000000000000
    return n + 1


def through(n: int) -> int:
    """It changes nothing itself."""
    replaced(1)
    return n + 2


def through_two(n: int) -> int:
    through(1)
    return n + 3


def reads(n: int) -> int:
    return n + G


def two(a: int, b: int) -> int:
    return a * 1000 + b


def changes_with_two(a: int, b: int) -> int:
    replaced(1)
    return a - b


def positive(n: int) -> bool:
    replaced(1)
    return n > 0


def by_argument():
    # The first argument is read before the second changes the variable.
    print(two(G, add(1)))
    print(two(add(1), G))
    print(two(G, H) + add(3))


def by_the_call():
    # What is called changes the variable while its parameter is in use.
    print(replaced(G))
    print(through(G))
    print(through_two(G))
    print(changes_with_two(G, G + 1))
    # What runs before the one that is saved is saved, too.
    print(changes_with_two(add(4), G))
    print(replaced(H))
    print(reads(G))


def by_name():
    # In the order they are written.
    print(two(b=G, a=add(1)))
    print(two(b=add(1), a=G))
    print(changes_with_two(b=G, a=add(5)))
    print(changes_with_two(b=add(5), a=G))


def as_operand():
    print(G + add(1))
    print(add(1) + G)
    print(G - replaced(G))
    print(G + 1 < add(1) + G)
    print(G < add(200000000000000000000) + 300000000000000000000 < G + 1)


def in_conditions():
    global G
    if G > 0 and positive(G) and G < add(1) + G:
        print(1)
    if G < 0 or positive(G) or G < add(1):
        print(2)
    if G < 0:
        print(3)
    elif replaced(G) > G:
        print(4)
    elif replaced(G) <= G + 1:
        print(5)
    rounds = 0
    while replaced(G) < 400000000000000000000 and rounds < 3:
        G += 1
        rounds += 1
    print(G)
    # The one in the middle is read once, before the call changes the variable.
    G = 100000000000000000000
    print(0 < G < replaced(G))


def in_a_loop():
    global G
    for i in range(3):
        before = G
        G = G * 2 + i
        print(two(before, replaced(G)))


def stored():
    global G
    G = replaced(G)
    print(G)
    G += add(1)
    print(G)
    G = G
    print(G)


def narrowed(n: int):
    global K
    # An int32 is due, so the sum's `int` is checked.
    K += n
    print(K)


def second_name_of_one_that_stays() -> int:
    b = H
    return b * 2


def second_name_of_one_that_changes() -> int:
    b = G
    add(1)
    return b


def second_name_before_a_change_two_calls_away() -> int:
    b = G
    c = b
    through_two(1)
    return c - b + b


def second_name_in_one_branch(yes: bool) -> int:
    global G
    b = G
    if yes:
        G = 300000000000000000000
    return b


def second_name_in_a_loop() -> int:
    global G
    all: int = 0
    for i in range(3):
        b = G
        G += 100000000000000000000
        all = all * 10 + b
    return all


def second_names_of_globals():
    print(second_name_of_one_that_stays())
    print(second_name_of_one_that_changes())
    print(second_name_before_a_change_two_calls_away())
    print(second_name_in_one_branch(False))
    print(second_name_in_one_branch(True))
    print(second_name_in_a_loop())


def saved_in_a_return() -> int:
    return changes_with_two(G, replaced(G))


def saved_in_a_bound():
    global G
    # Each bound is worked out with what the variable held before the call.
    G = 7
    for i in range(replaced(G) - 7, 4):
        print(i)
    G = 7
    for i in range(11, through(G), -1):
        print(i)


def even(n: int, k: int32) -> int:
    """It changes the variable whose number it was given only through the other one."""
    if k == 0:
        return n
    return odd(G, k - 1) + n


def odd(n: int, k: int32) -> int:
    global G
    G += 1
    return even(G, k) + n


def loop_over_a_global():
    """Each round stores the variable of the module, which `add` changes meanwhile."""
    global G
    for G in range(G, G + 2):
        b = G
        print(add(2) + b)
        print(G)


by_argument()
by_the_call()
by_name()
as_operand()
in_conditions()
in_a_loop()
stored()
narrowed(2147483000)
second_names_of_globals()
constants()
operators()
conversions()
parameters()
second_names()
loops()
float_order()
loop_over_a_global()
print(saved_in_a_return())
saved_in_a_bound()
print(even(G, 3))
# The code of the module itself.
print(G + add(1))
print(two(G, replaced(G)))
if replaced(G) != G:
    print(G)
G = through(G)
print(G)
i: int = 0
for i in range(G, G + 6, 2):
    if i == G + 2:
        continue
    print(i)
print(i)
