# In an implicitly readonly dunder a field bound to a local declared mutable
# is refused (`self` is readonly): a cost of LANGUAGE_FEATURES "Readonly
# locals", whose remedy is `cur = self.head` or `cur: readonly[Node] | None`.
from tpy import int32


class Node:
    v: int32
    next: "Node | None"

    def __init__(self, v: int32) -> None:
        self.v = v
        self.next = None


class Chain:
    head: Node | None

    def __init__(self) -> None:
        self.head = None

    def __len__(self) -> int32:
        n = 0
        cur: Node | None = self.head  # tpyc: error(/Cannot pass readonly\[Node \| None\] as mutable Node \| None in variable 'cur' -- declare it 'readonly\[Node\] \| None' or drop the annotation/)
        while cur is not None:
            n += 1
            cur = cur.next
        return n


print(len(Chain()))
