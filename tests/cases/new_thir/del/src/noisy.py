# The classes of `part_modules`.
from tpy import *


class Noisy:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        say(self.n)


class Quiet:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def say(n: int32) -> None:
    print("noisy", n)
