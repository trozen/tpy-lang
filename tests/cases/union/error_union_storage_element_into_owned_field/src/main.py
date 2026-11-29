# A loop element bound to the union's own storage, written into a union
# field: the storage would copy-assign whole, which no conversion renders
# yet, so it is refused (BUGS.md#storage-union-element-at-mutable-borrow-slot).
from tpy import int32


class Node:
    def __init__(self, v: int32) -> None:
        self.v = v


class Holder:
    def __init__(self, u: Node | int32) -> None:
        self.u = u  # tpyc: warning(/copies/)


def main() -> None:
    ys: list[Node | int32] = [Node(1), 2]
    h = Holder(Node(0))
    for u in ys:
        h.u = u  # tpyc: warning(/copies/) error(/field_write.lift.borrow/)


main()
