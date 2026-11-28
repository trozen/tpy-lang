# A plain __iter__ is refused on a readonly receiver even when it writes nothing.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Iterator
from tpy import int32, readonly


class Count:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __iter__(self) -> Iterator[int32]:
        return iter(range(self.n))


def total(c: readonly[Count]) -> int32:
    t = 0
    for x in c:  # tpyc: error(/'Count.__iter__' is not declared readonly/)
        t += x
    return t


print(total(Count(3)))
