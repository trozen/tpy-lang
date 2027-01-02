from tpy import int32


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

    def bump(self) -> None:
        self.n += 10


class Lend:
    """`b` lends its value and writes to it."""
    _b: B

    def __init__(self) -> None:
        self._b = B(0)

    @property
    def b(self) -> B:
        return self._b

    @b.setter
    def b(self, v: B) -> None:
        v.n += 10
