# An escaping closure over a tuple local holding a readonly @nocopy object can
# neither take it over nor copy it (LANGUAGE_FEATURES.md "Readonly locals").
from typing import Callable

from tpy import Own, int32, nocopy, readonly


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def mkt(n: int32) -> Own[readonly[tuple[N, int32]]]:
    return (N(n), n)


def f() -> Callable[[], int32]:
    t = mkt(1)

    def g() -> int32:  # tpyc: error(/Escaping closure .g. cannot capture .t.: it holds a readonly @nocopy object/)
        return t[0].n
    return g


print(f()())
