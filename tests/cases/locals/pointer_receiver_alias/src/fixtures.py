# Shared records: an `A` held by `H`, a `Ptr[H]` holder, and lenders.
from __future__ import annotations
from tpy import Ptr, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    o: A | None
    a: A

    def __init__(self, n: int32) -> None:
        self.o = A(n)
        self.a = A(n)


class W:
    pp: Ptr[H]

    def __init__(self, h: H) -> None:
        self.pp = h


class Repo:
    h1: H
    h2: H

    def __init__(self) -> None:
        self.h1 = H(1)
        self.h2 = H(2)

    def find(self, k: int32) -> H | None:
        if k == 1:
            return self.h1
        if k == 2:
            return self.h2
        return None


class Bag:
    hp: Ptr[H]

    def __init__(self, h: H) -> None:
        self.hp = h

    def __getitem__(self, i: int32) -> Ptr[H]:
        return self.hp


def ptr(h: H) -> Ptr[H]:
    return h


def aptr(a: A) -> Ptr[A]:
    return a


def on(h: H) -> int32:
    return h.o.n if h.o is not None else -1
