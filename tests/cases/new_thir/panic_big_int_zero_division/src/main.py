# An `int` divided by 0. What stands to the right of the division does not run any more.
from tpy import *


def say(n: int) -> int:
    print(n)
    return n


def rest(a: int, b: int) -> int:
    return a // b + say(b + 5)


def main():
    print(rest(700000000000000000000, 4))
    print(rest(700000000000000000000, 0))


main()
