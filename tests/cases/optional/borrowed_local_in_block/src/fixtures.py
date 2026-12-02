# The records and owners the sections share: `first()` / `get()` / `b[i]`
# lend a pointer into the owner's list, so a write through the local shows
# through the owner.
from tpy import auto_readonly


class Rec:
    def __init__(self, n: int) -> None:
        self.n = n


class M:
    items: list[Rec]

    def __init__(self, n: int = 1) -> None:
        self.items = [Rec(n)]

    @auto_readonly
    def first(self) -> Rec | None:
        if self.items:
            return self.items[0]
        return None


def get(m: M) -> Rec | None:
    return m.first()


class Bag:
    recs: list[Rec]

    def __init__(self) -> None:
        self.recs = [Rec(1), Rec(2)]

    def __getitem__(self, i: int) -> Rec | None:
        if i < len(self.recs):
            return self.recs[i]
        return None


def head(m: M) -> int:
    return m.items[0].n
