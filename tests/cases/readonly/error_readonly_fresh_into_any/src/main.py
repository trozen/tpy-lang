# A fresh readonly result boxed into `Any` is refused: the box holds a
# mutable copy (LANGUAGE_FEATURES.md "Readonly locals").
from typing import Any

from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def f() -> None:
    x: Any = mk(5)  # tpyc: error(/Cannot pass readonly\[A\] into Any in variable 'x' -- use copy/)
    print(x is None)


f()
