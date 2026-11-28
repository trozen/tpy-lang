# A pack whose body only reads it, not declared readonly.
from tpy import int32


class Cell:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def size(*xs: Cell) -> int32:
    t = 0
    for x in xs:
        t += x.v
    return t
