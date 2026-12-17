# A holder of a readonly @nocopy object never gives it away: an owning sink
# would copy it, refused (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, nocopy, readonly


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def take(x: Own[N]) -> int32:
    return x.n


def f() -> None:
    p: readonly[N] | None = N(1)
    if p is not None:
        print(take(p))  # tpyc: error(/@nocopy type .N. cannot be copied into .x: Own\[N\].. A readonly object is never moved out/)


f()
