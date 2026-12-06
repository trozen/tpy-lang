# A fresh argument at a structural protocol parameter its callee writes, in a
# conditional operand, is lent as an lvalue for the call.
from typing import Protocol
from tpy import int32


class Sink(Protocol):
    def add(self, v: int32) -> None: ...


class Bag:
    items: list[int32]

    def __init__(self) -> None:
        self.items = []

    def add(self, v: int32) -> None:
        self.items.append(v)


def fill(s: Sink, n: int32) -> int32:
    s.add(n)
    return n


def cond(flag: bool) -> None:
    print("proto fresh", fill(Bag(), 3) if flag else 0)  # tpyc: ok
    b = Bag()
    print("proto lvalue", fill(b, 4) if flag else 0, len(b.items))  # tpyc: ok


def main() -> None:
    cond(True)
    cond(False)
