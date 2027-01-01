# C++ needs a constant above what names it: `Outer` holds an `Inner`, and that one starts with a
# constant of `Limits`, so `Outer` comes last.
from __future__ import annotations
from typing import Final
from tpy import *


class Outer:
    inner: Inner

    def __init__(self) -> None:
        self.inner = Inner()


class Limits:
    LOW: Final[int32] = 2
    HIGH: Final[int32] = LOW * 4


class Inner:
    n: int32 = Limits.HIGH


class Whole:
    STEP: Final[int32] = 4
    part: Part

    def __init__(self) -> None:
        self.part = Part()


class Part:
    # `Whole` needs this class first, so that C++ has no default here. The call names it.
    def add(self, n: int32, by: int32 = Whole.STEP) -> int32:
        return n + by


class Held:
    user: User

    def __init__(self) -> None:
        self.user = User()


class Steps:
    WIDE: Final[int32] = 6


class User:
    # `Whole` and `Part` need each other. That is nothing to this class: it stands behind `Steps`,
    # before `Held`, and C++ has the default.
    def up(self, n: int32 = Steps.WIDE) -> int32:
        return n + 1


def of_class(n: int32 = Limits.LOW) -> int32:
    return n


def main() -> None:
    o = Outer()
    o.inner.n += 1
    print("order", o.inner.n)
    print("order", Inner().n)
    print("order", Whole().part.add(1))
    print("order", Held().user.up())
    print("order", of_class())
