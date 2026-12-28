# A step of the type `int` that turns out to be 0 is a ValueError once start, stop and step have
# run, and also where there would be no round.
from tpy import *


def say(n: int) -> int:
    print(n)
    return n


def loop(a: int, b: int, c: int):
    for i in range(say(a), say(b), say(c)):
        print(i)


def main():
    loop(100000000000000000000, 100000000000000000005, 4)
    loop(5, 5, 0)
    print(9)


main()
