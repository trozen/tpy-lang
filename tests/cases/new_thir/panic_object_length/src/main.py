# The truth of an object whose `__len__` gives a negative number.
from tpy import *


class Bag:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __len__(self) -> int32:
        print("len", self.n)
        return self.n


def main() -> None:
    bag = Bag(1)
    print(bool(bag))
    bag.n = -1
    if bag:
        print("never")


main()
