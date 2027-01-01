# `__getitem__` gives a new object (`Own`): the name that takes it holds it.
from tpy import int32, Own


class Node:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Maker:
    def __init__(self) -> None:
        pass

    def __getitem__(self, i: int32) -> Own[Node]:
        return Node(i)


def take(m: Maker) -> int32:
    n = m[7]  # tpyc: ok
    k = m[7]
    n.v += 1
    return n.v * 10 + k.v


def main() -> None:
    print(take(Maker()))


main()
