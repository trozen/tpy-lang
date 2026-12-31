# A module whose `print` is its own, over a function of a module that uses the builtin.
from tpy import int32
from part_plain import plain


def print(x: str) -> None:
    plain("shout: " + x)


class Loud:
    n: int32

    def __init__(self, n: int32) -> None:
        plain("loud")
        self.n = n
