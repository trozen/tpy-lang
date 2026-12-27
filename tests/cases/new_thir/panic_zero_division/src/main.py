# A whole number divided by 0. What stands to the right of the division does not run any more.
from tpy import *


def ratio(a: int32, b: int32) -> float:
    return a / b


def say(n: int32) -> int32:
    print(n)
    return n


def rest(a: int32, b: int32) -> int32:
    return a % b + say(b + 5)


def main():
    print(ratio(1, 2))
    print(rest(7, 4))
    print(rest(7, 0))


main()
