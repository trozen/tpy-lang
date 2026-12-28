# A recursive alias without type parameters stops the copy as a generic one
# does.
from __future__ import annotations
from tpy import copy, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


type Tree = N | list[Tree]


def inspect(t: Tree) -> None:
    match t:
        case list() as xs:
            c = copy(xs)  # tpyc: error(/Cannot copy non-copyable type 'list\[Tree\]' \(type argument 'Tree' is non-copyable\)/)
            print(len(c))
        case N() as n:
            print(n.k)


def main() -> None:
    t: Tree = N(1)
    inspect(t)


main()
