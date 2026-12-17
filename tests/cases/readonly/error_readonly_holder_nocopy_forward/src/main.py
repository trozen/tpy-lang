# An Own[readonly[N]] parameter forwarded into readonly storage is still a copy
# of its @nocopy object, refused (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, nocopy, readonly


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def keep(x: Own[readonly[N]]) -> int32:
    return 0


def f(a: Own[readonly[N]]) -> None:
    print(keep(a))  # tpyc: error(/@nocopy type .N. cannot be copied into .x: Own\[readonly\[N\]\].. A readonly object is never moved out/)


f(N(1))
