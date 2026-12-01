# A subclass defined before its base sees the base's `__init__` fields (no second field),
# the ancestors above the base and the base's overload variants.
from typing import overload

from tpy import int32


class Root:
    r: int32

    def __init__(self) -> None:
        self.r = 0


class Sub(Mid):
    def __init__(self, x: int32) -> None:
        super().__init__(x)
        self.x = x  # tpyc: ok -- Mid's field, not a new one on Sub


class Mid(Root):
    def __init__(self, x: int32) -> None:
        super().__init__()
        self.x = x


# The base's variants are named before the subclass's members: both are
# called, and the subclass's own method beside them.
class OverSub(OverBase):
    def g(self, x: int32) -> int32:
        return 999


class OverBase:
    @overload
    def f(self, x: int32) -> int32: ...
    @overload
    def f(self, x: str) -> int32: ...
    def f(self, x: int32 | str) -> int32:
        if isinstance(x, str):
            return 0
        return x


def main() -> None:
    s = Sub(5)
    # A Mid view of a Sub reaches only Mid's members, unlike CPython's
    # dynamic attribute lookup: the warning says so.
    m: Mid = s  # tpyc: warning(/upcast narrows .Sub. to .Mid./)
    m.x = 9  # the one field, seen through the base
    print("forward base:", s.x)
    print("forward base ancestor:", s.r)  # Root's field, through Mid
    o = OverSub()
    print("forward base variants:", o.f(5), o.f("a"), o.g(1))  # tpyc: ok


main()
