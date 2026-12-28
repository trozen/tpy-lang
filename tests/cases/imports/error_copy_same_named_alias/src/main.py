# Two modules each name a recursive alias `Tree`; the imported one stops the
# copy, though the local one is already being asked.
from __future__ import annotations
import libtree
from tpy import copy, int32

type Tree[T] = T | list[libtree.Tree[T]] | list[Tree[T]]


class Holder:
    vals: list[Tree[int32]]

    def __init__(self) -> None:
        self.vals = []


def main() -> None:
    h = Holder()
    h2 = copy(h)  # tpyc: error(/Cannot copy non-copyable type 'Holder'/)
    print(len(h2.vals))


main()
