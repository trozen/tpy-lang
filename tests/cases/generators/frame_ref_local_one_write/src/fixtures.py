# Shared types: a reference record, a holder reaching it through a field, a
# @property, a call and a list.
from tpy import int32


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    a: P
    xs: list[P]

    def __init__(self) -> None:
        self.a = P(1)
        self.xs = [P(2), P(3)]

    @property
    def pp(self) -> P:
        return self.a

    def geth(self) -> "H":
        return self
