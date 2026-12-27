# Both arguments are copyable and have `get`, so neither overload is better,
# whatever the class's type argument is.
from __future__ import annotations
from typing import Protocol
from tpy import Copyable, dispatch, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class W[T]:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def get(self) -> int32:
        return self.k


class HasK(Protocol):
    def get(self) -> int32: ...


@dispatch
def choose(x: Copyable, y: HasK) -> int32:
    return 1


@dispatch
def choose(x: HasK, y: Copyable) -> int32:
    return x.get()


def main() -> None:
    print(choose(W[N](7), W[int32](8)))  # tpyc: error(/[Aa]mbiguous/)


main()
