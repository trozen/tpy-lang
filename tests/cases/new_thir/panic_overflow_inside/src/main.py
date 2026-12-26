# As panic_overflow, with the overflow inside of a `-`: G is 2147483647 here.
from tpy import *

G = 2147483647


def put(n: int32) -> int32:
    global G
    G = n
    print(n)
    return n


print(1)
x = put(2147483647) - 1
print((-(-G - 2)) + put(3))
print(4)
