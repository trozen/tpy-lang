# The chain of a recursive class ends at the field that decides, not at the
# class itself.
from __future__ import annotations
from tpy import Copyable, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Node[T]:
    kids: list[Node[T]]
    v: T | None

    def __init__(self) -> None:
        self.kids = []
        self.v = None


class Keep[T: Copyable]:
    n: int32

    def __init__(self) -> None:
        self.n = 1


def main() -> None:
    k = Keep[Node[N]]()  # tpyc: error(/'Node\[N\]' does not satisfy bound 'Copyable'/)
    print(k.n)


main()
