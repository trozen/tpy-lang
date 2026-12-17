# A defaulted reference `T`: each defaulted call builds its own object
# (`make_default()`), which no other object sees; a caller's object passed
# explicitly is the one the call mutates.
from typing import Protocol

from tpy import Default, int32, make_default


class Bumps(Default, Protocol):
    def bump(self) -> int32: ...


class Cell:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> int32:
        self.n += 1
        return self.n


def bump_default[T: Bumps](c: T | None = None) -> int32:
    if c is None:
        # The defaulted call's own object.
        fresh: T = make_default()  # tpyc: ok
        return fresh.bump()
    held = c
    return held.bump()


class Keep[T: Default]:
    v: T

    def __init__(self, x: T | None = None) -> None:
        if x is None:
            self.v = make_default()  # tpyc: ok
        else:
            # CPython stores the caller's object; a reference `T` is copied.
            self.v = x  # tpyc: warning(/may copy T into field/)


def main() -> None:
    shared = Cell()
    # Each defaulted call writes a fresh object: no other object sees it.
    print("ref default", bump_default[Cell](), bump_default[Cell](), shared.n)
    # The caller's object is bumped, not a copy.
    print("ref explicit", bump_default(shared), bump_default(shared), shared.n)
    k = Keep[Cell]()  # tpyc: ok
    print("ref ctor default", k.v.n)
    orig = Cell()
    # The warned copy: a later write to `orig` does not reach the field.
    kept = Keep[Cell](orig)
    orig.bump()
    print("ref ctor copy", kept.v.n, orig.n)
