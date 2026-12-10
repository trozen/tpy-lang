# Re-pointing an Optional local at an `Own[Rec | None]` `__getitem__` subscript
# is refused (BUGS.md#owning-optional-getitem-reseat-rejects).
from tpy import Own


class Rec:
    def __init__(self, n: int) -> None:
        self.n = n


class C:
    k: int

    def __init__(self) -> None:
        self.k = 3

    def __getitem__(self, i: int) -> Own[Rec | None]:
        if i > 0:
            return Rec(i + self.k)
        return None


def reseat(c: C) -> None:
    hi: Rec | None = None
    hi = c[2]  # tpyc: error(/reseat\.borrow_source/)
    if hi is not None:
        print(hi.n)


reseat(C())
