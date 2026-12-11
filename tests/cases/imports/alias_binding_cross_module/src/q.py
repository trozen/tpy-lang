from tpy import int32


class Node:
    n: int32

    def __init__(self) -> None:
        self.n = 0


type Tree = None | int32 | Node | list[Tree]
