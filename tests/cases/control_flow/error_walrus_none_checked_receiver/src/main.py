# A walrus used directly as a None-checked receiver is refused, located
# (BUGS.md#walrus-none-checked-receiver); CPython reads the field.
from __future__ import annotations
from tpy import int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    o: A | None

    def __init__(self, n: int32) -> None:
        self.o = A(n)


class Repo:
    h1: H

    def __init__(self) -> None:
        self.h1 = H(1)

    def find(self, k: int32) -> H | None:
        if k == 1:
            return self.h1
        return None


def main() -> None:
    r = Repo()
    # The walrus of a lent `H | None` as the receiver of `.o`.
    o = (w := r.find(1)).o  # tpyc: error(/expr\.walrus/)
    print(o.n if o is not None else -1, w is not None)


main()
