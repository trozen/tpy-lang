# Loops over numbers: how far, which way and by what they go, where the variable lives, and
# whether they count in the variable itself or in a hidden one.
from tpy import *

from part_jumps import jumps
from part_variable import variable

G = 3
done = 0


def say(n: int32) -> int32:
    print(n)
    return n


def show_k():
    print(k)


def change_k():
    global k
    k += 100


def bounds(a: int32, b: int32):
    print(100)
    for i in range(b):
        print(i)
    for j in range(a, b):
        print(j)
    # Constants stand in the loop itself.
    for k in range(-1, 2):
        print(k)
    for m in range(b, a):
        print(m)
    for low in range(-2147483648, -2147483646):
        print(low)


def steps_written(a: int32, b: int32):
    print(200)
    for i in range(a, b, 2):
        print(i)
    for j in range(b, a, -2):
        print(j)
    # By 1 the next number always fits, whichever way.
    for k in range(b, a, -1):
        print(k)
    for m in range(a, b, 1):
        print(m)
    # The last number of the type is reached and not passed.
    for top in range(2147483640, 2147483647, 7):
        print(top)
    # Here the number after the last does not fit.
    for near in range(2147483640, 2147483647, 3):
        print(near)
    for under in range(-2147483640, -2147483648, -5):
        print(under)
    # The numbers do not depend on what the body does to the variable.
    for own in range(0, 8, 3):
        own += 10
        print(own)
    for high in range(2147483645, 2147483647):
        print(high)
    for deep in range(-2147483646, -2147483648, -1):
        print(deep)


def steps_computed(a: int32, b: int32, s: int32):
    print(300)
    for i in range(a, b, s):
        print(i)
    for j in range(b, a, -s):
        print(j)


def order():
    print(400)
    # Each runs once, from left to right, before the first round.
    for i in range(say(1), say(6), say(2)):
        print(i)
    # One that has to run early inside a sum stays inside it.
    for j in range(say(5) - say(3)):
        print(j)


def add(n: int32) -> int32:
    global G
    G += n
    return n


def of_the_module():
    """What the loop goes by is read once: `G` changes afterwards."""
    global done
    print(500)
    for i in range(G, G + add(2)):
        add(i)
    print(G)
    for done in range(2):
        print(done)
    print(done)


def inside_others(n: int32) -> int32:
    """In a branch and in another loop."""
    if n > 1:
        for i in range(n):
            n += i
    else:
        for j in range(3):
            n -= j
    while n > 4:
        for k in range(2):
            n -= k + 1
    return n


bounds(1, 3)
steps_written(1, 6)
steps_computed(0, 7, 3)
steps_computed(5, 0, -2)
steps_computed(2, 2, 1)
steps_computed(2147483640, 2147483647, 4)
order()
of_the_module()
print(inside_others(4))
print(inside_others(1))
variable()
jumps()

# At the level of a module the variable is one of the module.
print(600)
for i in range(3):
    if i == 1:
        continue
    print(i)
print(i)
for i in range(i, 0, -1):
    i += 10
    print(i)
for i in range(0):
    print(i)
print(i)
for i in range(2):
    for i in range(5, 7):
        print(i)
    print(i)

# Functions that the body calls read and change the variable; the loop goes on as it was.
print(700)
k = 0
for k in range(4):
    show_k()
    change_k()
    show_k()
    if k == 102:
        break
show_k()
