# A setter with `self: Own[Self]` takes its receiver as a consuming method does:
# a borrowed one is copied, warned; an owned one moves at the call.
from typing import Self
from tpy import int32, Own


class Slot:
    h: "Giver"

    def __init__(self) -> None:
        self.h = Giver()


class Giver:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [1, 2]

    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self: Own[Self], v: Slot) -> None:
        self.xs.append(3)
        v.h = self


def borrowed(h: Giver, s: Slot) -> None:
    h.p = s  # tpyc: warning(/copies Giver into owned storage/)


def main() -> None:
    h = Giver()
    s = Slot()
    borrowed(h, s)
    # CPython appends to the one object both names hold.
    print("consume borrowed", len(s.h.xs))
    t = Slot()
    h.p = t  # tpyc: ok
    print("consume owned", len(t.h.xs) > 2)
