# Declares the same union shape as its sibling module under its own alias,
# neither importing the other: each storage slot spells the expanded union,
# which needs neither module's alias.
from figures import Square, Tri
type MyFig = Square | Tri


def describe(s: MyFig) -> str:
    if isinstance(s, Square):
        return "square"
    assert isinstance(s, Tri)
    return "tri"


def grow(s: MyFig) -> None:
    if isinstance(s, Square):
        s.side += 1


def main() -> None:
    sq = Square(10)
    c: MyFig = sq  # tpyc: ok
    grow(c)  # the parameter aliases `sq`: the write is seen through it
    print("part_b:", describe(c), sq.side)
    d: MyFig = Tri(3)  # a fresh value in this module's storage slot
    print("part_b:", describe(d))
