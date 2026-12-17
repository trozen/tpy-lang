# An escaping closure copies the object a readonly holder keeps, which a
# @nocopy type refuses (LANGUAGE_FEATURES.md "Readonly locals").
from typing import Callable

from tpy import int32, nocopy, readonly


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def f() -> Callable[[], int32]:
    p: readonly[N] = N(1)

    def g() -> int32:  # tpyc: error(/Escaping closure .g. cannot capture .p.: it holds a readonly @nocopy object/)
        return p.n
    return g


print(f()())
