# The record and tuple shapes the unpack sections share.
from tpy import Own


class P:
    def __init__(self, x: int) -> None:
        self.x = x


class Holder:
    pair: tuple[P, int]

    def __init__(self) -> None:
        self.pair = (P(1), 2)


def make(x: int) -> tuple[Own[P], int]:
    return (P(x), x + 1)
