# An `int` that the type it is converted to does not have. What stands to the right of the
# conversion does not run any more.
from tpy import *


def say(n: int32) -> int32:
    print(n)
    return n


def shortened(n: int) -> int32:
    return int32(n) + say(1)


def main():
    print(uint8(shortened(254)))
    print(shortened(-2147483648))
    print(shortened(100000000000000000000))


main()
