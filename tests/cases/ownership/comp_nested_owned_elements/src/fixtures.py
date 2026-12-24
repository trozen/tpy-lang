# What the modules share: a class whose list shows a moved-out object, and a
# source that gives its elements up.
from typing import Iterator, Self
from tpy import int32, Own


class P:
    n: int32
    xs: list[int32]

    def __init__(self, n: int32):
        self.n = n
        self.xs = [n, n + 1]

    def __hash__(self) -> int:
        return self.n

    def __eq__(self, o: "P") -> bool:
        return self.n == o.n

    def finish(self: Own[Self]) -> int32:
        return len(self.xs)


def ps() -> Iterator[Own[P]]:
    yield P(1)
    yield P(2)


def show(tag: str, rows: list[list[P]]) -> None:
    print(tag, [[len(p.xs) for p in row] for row in rows])
