from tpy import int32, Ptr


class Node:
    p: Ptr[int32]

    def __init__(self) -> None:
        self.p = None


type Tree = Node | list[Tree]
