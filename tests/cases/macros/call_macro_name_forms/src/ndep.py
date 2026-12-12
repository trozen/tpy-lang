# What the name-form macros reach through macro_deps.
from struct import calcsize  # noqa: F401  (a call macro re-exported)

from tpy import Own, int32


def val() -> int32:
    return 2


def kf(a: int32, k: int32 = 0) -> int32:
    return a * 10 + k


def fk(k: int32 = 0) -> int32:
    return k + 1


class MyError(Exception):
    pass


class DepErr(Exception):
    pass


class Pt:
    def __init__(self, x: int32) -> None:
        self.x = x


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


def lst() -> Own[list[int32]]:
    return [5, 6]


def opt(n: int32) -> int32 | None:
    return n


def rec() -> Own[Rec]:
    return Rec(9)


def id_fn[T](x: T) -> T:
    return x


