# Variables: of the module, first assigned in a branch or a loop, a parameter that is
# assigned, names that C++ keeps for itself, and the smallest number.
from tpy import *

LIMIT = 4
total = 0
ready = False


def branch(c: bool) -> int32:
    if c:
        x = 1
    elif LIMIT > 3:
        x = 2
    else:
        x = 3
    return x


def two_in_a_branch(c: bool) -> int32:
    if c:
        x = 1
        y = 2
    else:
        x = 3
        y = 4
    # Both are declared before the `if`, as both are read after it.
    return x * 10 + y


def in_an_elif(n: int32) -> None:
    if n < 1:
        print(n)
    elif n < 5:
        only_here = n * 2
        while only_here > 3:
            only_here -= 1
        print(only_here)
    print(n)


def loop(n: int32) -> int32:
    global total
    while n > 0:
        if n > 2:
            y = n
        else:
            y = 1
        z = y * 2
        total += z
        n -= 1
    return total


def forever(new: int32) -> int32:
    default = new
    while True:
        default += 1
        if default > 10:
            return default


def turns(b: bool, n: int32) -> int32:
    # A `not` around it does not hide that the loop never ends by its condition.
    while not (b and False):
        n += 1
        if n > 3:
            return n


def lowest() -> int32:
    low = -2147483648
    print(-2147483648)
    return low + 1


def nothing(k: int32) -> None:
    """Returns early, without a result."""
    if k > 1:
        return
    print(k)


print(branch(True))
print(branch(False))
print(two_in_a_branch(True))
print(two_in_a_branch(False))
in_an_elif(0)
in_an_elif(4)
in_an_elif(5)
print(loop(LIMIT))
print(forever(1))
print(turns(True, 1))
print(lowest())
nothing(1)
nothing(2)
ready = not ready
if ready:
    print(total)
while total > 10:
    total -= 7
print(total)
