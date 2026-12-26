# The class comes back through the star of its own package.
from pkg import *


def grow(b: "Box") -> int:  # tpyc: ok
    b.w += 1
    return cube(b.w)


class Box:
    w: int

    def __init__(self) -> None:
        self.w = 1


def demo() -> None:
    b = Box()
    print("package", grow(b), b.w)
