# A method's missed bound is named as a function's is, for a bound that
# inherits `Copyable` too.
from __future__ import annotations
from typing import Protocol
from tpy import Copyable, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Dup(Copyable, Protocol):
    pass


class Holder:
    u: N | int32

    def __init__(self) -> None:
        self.u = 1


class Asks[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def need[U: Dup](self, other: T, x: U) -> int32:
        return 1


def main() -> None:
    a = Asks(1)
    print(a.need(2, Holder()))  # tpyc: error(/'Holder' does not satisfy bound 'Dup' for type parameter 'U' of 'need'/)


main()
