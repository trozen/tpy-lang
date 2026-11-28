# A receiver-only readonly method does not meet a @readonly requirement,
# which promises its argument unwritten too.
# Rule: docs/LANGUAGE_FEATURES.md "`self: readonly[Self]`".
from typing import Protocol, Self
from tpy import int32, readonly


class Cell:
    def __init__(self, n: int32) -> None:
        self.n = n


class Reader(Protocol):
    @readonly
    def fetch(self, b: Cell) -> int32: ...


class Fill:
    def __init__(self) -> None:
        pass

    def fetch(self: readonly[Self], b: Cell) -> int32:
        b.n = 4
        return b.n


def indirect(r: readonly[Reader], b: Cell) -> int32:
    return r.fetch(b)


def main() -> None:
    b = Cell(2)
    print(indirect(Fill(), b), b.n)  # tpyc: error(/does not conform to protocol Reader/)


main()
