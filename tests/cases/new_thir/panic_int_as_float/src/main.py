# An `int` that no float is next to, where a float is due. What ran before is printed.
from tpy import *


def more(n: int) -> float:
    return 0.5 + n


def main():
    big: int = 1
    for i in range(310):
        if i > 306:
            print(more(big))
        big *= 10


main()
