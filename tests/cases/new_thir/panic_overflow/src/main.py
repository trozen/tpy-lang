# An overflow ends the program when its turn comes: what was printed before stays, and
# the call on the right does not run any more.
from tpy import *

G = 2147483647


def put(n: int32) -> int32:
    global G
    G = n
    print(n)
    return n


print(1)
x = put(2147483647) - 1
print((G + 1) + put(3))
print(4)
