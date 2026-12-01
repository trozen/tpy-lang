# A renamed binding of an operator dunder is refused: the operator reaches
# the method, so the rename would be silently ignored.
from tpy import int32
from tpy.extern import native


@native
class Node:
    v: int32

    @native("add")
    def __add__(self, other: Node) -> Node: ...  # tpyc: error(/cannot rename operator method '__add__'/)


def main() -> None:
    a = Node(1)
    print((a + Node(2)).v)


main()
