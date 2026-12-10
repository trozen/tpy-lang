# A chain binding through a subscript hop aliases the member and holds an
# element loan: growing the list warns.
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
    r = hs[0].m.r  # tpyc: ok
    r.v = 5
    hs.append(Holder(2))  # tpyc: warning(/Mutation of 'hs' while borrowed \('append' may invalidate references\)/)
    print(hs[0].m.r.v)


def main() -> None:
    f([Holder(1)])


main()
