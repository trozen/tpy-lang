# A fresh readonly @nocopy result is refused at mutable owned storage: it has
# no copy (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, nocopy, readonly


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def take(x: Own[N]) -> int32:
    return x.n


def mk(n: int32) -> Own[readonly[N]]:
    return N(n)


def f() -> None:
    print(take(mk(1)))  # tpyc: error(/Cannot pass readonly\[N\] as mutable N in argument 'x' -- it is @nocopy/)


f()
