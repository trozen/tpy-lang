# A chain binding through a subscript hop (`hs[0].m.r`) is refused: no loan
# is filed on the element (BUGS.md#chain-subscript-hop-bind-unloaned).
from tpy import int32


class Inner:
    def __init__(self, v: int32) -> None:
        self.v = v


class Mid:
    r: Inner

    def __init__(self, v: int32) -> None:
        self.r = Inner(v)


class Holder:
    m: Mid

    def __init__(self, v: int32) -> None:
        self.m = Mid(v)


def f(hs: list[Holder]) -> None:
    r = hs[0].m.r  # tpyc: error(/decl\.slot_type/)
    r.v = 5
    print(hs[0].m.r.v)


def main() -> None:
    f([Holder(1)])


main()
