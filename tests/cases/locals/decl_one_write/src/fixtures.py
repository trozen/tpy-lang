# Records the declaration sections bind into: each section writes through
# its local after binding and prints what the holder sees.
from __future__ import annotations
from tpy import int32, readonly


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    m: int32

    def __init__(self, m: int32) -> None:
        self.m = m


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    p: P
    xs: list[P]
    t: tuple[P, int32]
    o: P | None
    a: P
    jar: A

    def __init__(self) -> None:
        self.p = P(1)
        self.xs = [P(2), P(3)]
        self.t = (P(4), 0)
        self.o = P(5)
        self.a = P(6)
        self.jar = A(7)

    @property
    def pp(self) -> P:
        return self.p

    def geth(self) -> H:
        return self

    def find(self, k: int32) -> P | None:
        return self.p

    def peek_ro(self) -> readonly[H]:
        return self
