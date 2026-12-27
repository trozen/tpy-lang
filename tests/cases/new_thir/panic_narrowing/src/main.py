# A number that the type it is converted to does not have. What stands to the right of the
# conversion does not run any more.
from tpy import *


def bump(x: uint8) -> uint8:
    return x + 1


def say(n: int32) -> int32:
    print(n)
    return n


def shortened(n: int64) -> int32:
    return int32(n) + say(1)


def main():
    print(bump(254))
    print(shortened(41))
    print(shortened(3000000000))


main()
