# Fields of every type that a class can have, given by a constructor and changed through a second name.
from tpy import *


class All:
    yes: bool
    x: float
    y: float32
    small: uint8
    large: int64
    raw: bytes

    def __init__(self, yes: bool, x: float, y: float32, small: uint8, large: int64,
                 raw: bytes) -> None:
        self.yes = yes
        self.x = x
        self.y = y
        self.small = small
        self.large = large
        self.raw = raw

    def change(self) -> None:
        self.yes = not self.yes
        self.x /= 4.0
        self.y += self.y
        self.small += 5
        self.large *= 3
        self.raw += b", and some bytes more"


def show(a: readonly[All]) -> None:
    print("fields", a.yes)
    print("fields", a.x)
    print("fields", a.y)
    print("fields", a.small)
    print("fields", a.large)
    print("fields", a.raw)


def fields() -> None:
    a = All(True, 1.5, 0.25, 250, 3000000000, b"bytes")
    b = a
    raw = a.raw
    # Every field gets another value through the one name, and is read through the other.
    b.change()
    show(a)
    # What was read before is as it was.
    print("fields", raw)
