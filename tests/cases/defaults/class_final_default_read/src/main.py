# A `Final` class constant read by a default, resolved where the def is
# written: through its own class body (not the module's `Final` of that
# name), its class, a nested class's path and a subclass.
from __future__ import annotations
from typing import Final
from tpy import int32

K: Final[int32] = 7


class C:
    K: Final[int32] = 13

    def __init__(self) -> None:
        pass

    # bare name in the class body: the class constant above, not the module
    # Final
    def f(self, x: int32 = K) -> int32:  # tpyc: ok
        return x


class CV:
    V: Final[int32] = 13


# through its class
def fcv(x: int32 = CV.V) -> int32:  # tpyc: ok
    return x


class Outer:
    class Inner:
        J: Final[int32] = 5


# through a nested class's path
def fnested(x: int32 = Outer.Inner.J) -> int32:  # tpyc: ok
    return x


class B:
    K: Final[int32] = 4


class Sub(B):
    pass


# through a subclass
def fsub(x: int32 = Sub.K) -> int32:  # tpyc: ok
    return x


def main() -> None:
    print("bare", C().f())
    print("member", fcv())
    print("nested", fnested())
    print("sub", fsub())


main()
