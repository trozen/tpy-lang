# An escaping lambda capturing a readonly @nocopy holder is refused, as a
# mutable one is (BUGS.md#lambda-capture-rc-unlowered), with no copy announced.
from typing import Callable

from tpy import Own, int32, nocopy, readonly

@nocopy
class N:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mkn(v: int32) -> Own[readonly[N]]:
    return N(v)


def p(x: readonly[N]) -> int32:
    return x.v


def fn() -> Callable[[], int32]:
    x = mkn(1)
    return lambda: p(x)  # tpyc: error(/Lambda cannot capture 'x': it holds @nocopy type 'N'/)


print(fn()())
