# A generic parameter at a reference `T`: an explicit argument is the
# caller's object, which the callee writes in place.
from typing import Protocol

from tpy import int32


class Bumps(Protocol):
    def bump(self) -> int32: ...


class Cell:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> int32:
        self.n += 1
        return self.n


def bump_through[T: Bumps](c: T) -> int32:
    # The callee writes through the parameter.
    return c.bump()  # tpyc: ok


def main() -> None:
    shared = Cell()
    # The caller's object, written in place.
    print("ref explicit", bump_through(shared), bump_through(shared), shared.n)
