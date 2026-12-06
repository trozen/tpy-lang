# A `T()` default at a reference `T`: the mutable-reference parameter is
# lent its own fresh object at each call, as the twin's `as_mut_lvalue`.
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


def bump_default[T: Bumps](c: T = T()) -> int32:
    # The callee writes through the defaulted parameter.
    return c.bump()  # tpyc: ok


class Keep[T]:
    def __init__(self, x: T = T()) -> None:
        self.v = x  # tpyc: warning(/may copy T into field/)


def main() -> None:
    shared = Cell()
    # Each defaulted call writes a fresh object: no other object sees it.
    print("ref default", bump_default[Cell](), bump_default[Cell](), shared.n)
    # An explicit argument is the caller's object, written in place.
    print("ref explicit", bump_default(shared), bump_default(shared), shared.n)
    k = Keep[Cell]()  # tpyc: ok
    print("ref ctor default", k.v.n)
