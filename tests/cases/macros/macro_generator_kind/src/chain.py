# An analyzed def whose nested def calls down a call chain; `keep_nested`
# keeps that nested def for `part_kept_chain` to place again.
from tpy import ValueType, int32
from genmac import keep_nested


def a0() -> int32:
    return 17


def a1() -> int32:
    return a0()


def a2() -> int32:
    return a1()


@keep_nested
def base() -> int32:
    def inner() -> int32:
        return a2()
    return inner()


class V(ValueType):
    n: int32

    def __init__(self) -> None:
        self.n = a2()


@keep_nested
def make_v() -> V:
    def inner() -> V:
        return V()
    return inner()
