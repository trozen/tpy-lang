from tpy import int32, Own


class C:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    n: int32
    c: C | None

    def __init__(self, n: int32) -> None:
        self.n = n
        self.c = C(n)


class Clear:
    """`q` empties what it is given."""
    @property
    def q(self) -> int32:
        return 0

    @q.setter
    def q(self, v: B) -> None:
        v.c = None


def mk_clear() -> Own[Clear]:
    return Clear()
