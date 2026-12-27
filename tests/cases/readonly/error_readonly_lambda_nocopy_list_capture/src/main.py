# An escaping lambda capturing an unannotated list of readonly @nocopy
# elements is refused (BUGS.md#lambda-capture-rc-unlowered), with no copy
# of the capture announced: the list has none.
from typing import Callable

from tpy import Own, int32, nocopy, readonly


@nocopy
class N:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mkn(v: int32) -> Own[readonly[N]]:
    return N(v)


def fn() -> Own[Callable[[], int32]]:
    xs = [mkn(1)]
    return lambda: xs[0].v  # tpyc: error(/Lambda cannot capture 'xs': it holds .*\(type argument 'readonly\[N\]' is non-copyable\)/)


print(fn()())
