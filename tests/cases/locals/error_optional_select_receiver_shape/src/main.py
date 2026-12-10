# An unproven field read off a select of an Optional element and a lent
# Optional is refused, located (BUGS.md#optional-select-mixed-storage-receiver).
from __future__ import annotations
from tpy import int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    a: A

    def __init__(self, n: int32) -> None:
        self.a = A(n)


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
    hs: list[H | None] = [H(3)]
    c = len(hs) > 0
    # The element arm is the list's stored optional, not a lent pointer.
    n = (hs[0] if c else r.find(1)).a.n  # tpyc: error(/field\.receiver_shape/)
    print(n)


main()
