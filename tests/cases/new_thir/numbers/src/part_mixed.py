# Two numbers of different types compare in the one type that has every value of the other.
from tpy import *


def whole(a: int32, b: int64, c: uint8):
    print(a < b)
    print(b == a)
    print(c == a)
    # Each comparison of a chain has its own type.
    print(1 < a < b < 5000000000)


def with_floats(a: int32, c: uint8, x: float, y: float32):
    print(a < x)
    print(x >= a)
    print(y < x)
    print(c < 0.5)
    # 0.1 is none of the values of a float32, so this is one of two floats.
    print(y < 0.1)


def mixed():
    whole(-1, 5000000000, 255)
    whole(2147483647, 2147483647, 0)
    whole(7, 8, 7)
    with_floats(-1, 1, -0.5, 0.5)
    # As a float32, the number would be 2147483648.
    with_floats(2147483647, 0, 2147483647.0, 0.0625)
    with_floats(2147483647, 0, 2147483647.5, 0.1)
