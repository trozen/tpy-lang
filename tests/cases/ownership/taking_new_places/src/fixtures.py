# The classes and callees the sibling modules use.
from typing import Any, Callable, TypedDict, Unpack
from tpy import Own, int32


class P:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class W:
    a: P

    def __init__(self, v: int32) -> None:
        self.a = P(v)


class Count:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> int32:
        self.n += 1
        return self.n


class E(Exception):
    n: int32
    xs: list[int32]

    def __init__(self, n: int32) -> None:
        super().__init__("e")
        self.n = n
        self.xs = []

    def log(self) -> list[int32]:
        return self.xs


class D(TypedDict):
    p: P
    n: int32


def fields(**k: Unpack[D]) -> int32:
    q = k["p"]
    q.v += 100
    return q.v


def twice(f: Callable[[], int32]) -> int32:
    f()
    return f()


def one() -> int32:
    return 1


def ident(p: P) -> P:
    return p


def show(a: Any) -> int32:
    if isinstance(a, P):
        return a.v
    return -1


def take(p: Own[P]) -> int32:
    p.v += 50
    return p.v
