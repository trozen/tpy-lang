# A filled `T()` default in a list literal is refused as the written
# `[gen[Cell](Cell())]` is (BUGS.md#generator-object-list-literal-rejects).
from typing import Iterator, Protocol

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


def gen[T: Bumps](c: T = T()) -> Iterator[int32]:
    yield c.bump()


def main() -> None:
    gs = [gen[Cell]()]  # tpyc: error(/expr.container_literal/)
    print(len(gs))


main()
