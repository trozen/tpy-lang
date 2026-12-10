# What the sections share: the @nocopy payload and its holders (a copy at
# any boundary fails the C++ build), a copyable record, and a @dynamic
# protocol whose argument conversion needs a statement temporary.
from typing import Protocol
from tpy import int32, Own, dynamic, nocopy


@nocopy
class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    o: A | None

    def __init__(self, n: int32) -> None:
        self.o = A(n)


def make_opt(n: int32) -> Own[A | None]:
    if n > 0:
        return A(n)
    return None


def pick(h: Holder) -> A | None:
    return h.o


def show(x: A | None) -> int32:
    return -1 if x is None else x.n


@dynamic
class Speaker(Protocol):
    def n(self) -> int32: ...


class Dog:
    def __init__(self, k: int32) -> None:
        self.k = k

    def n(self) -> int32:
        return self.k


def hear(s: Speaker) -> int32:
    return s.n()


class P:
    def __init__(self, n: int32) -> None:
        self.n = n
