# `__copy__[T: Copyable]` makes the class copyable only where its argument is.
# The bound is met by name of the protocol or of one that inherits it.
from __future__ import annotations
from typing import Protocol
from tpy import Copyable, Own, copy, int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def dup(self) -> int32:
        return self.k


class Cloneish(Copyable, Protocol):
    def dup(self) -> int32: ...


class S[T]:
    x: T

    def __init__(self, x: Own[T]) -> None:
        self.x = x

    def __copy__[T: Cloneish](self) -> Own[S[T]]:
        return S[T](copy(self.x))


def main() -> None:
    s = S[N](N(3))
    t = copy(s)  # tpyc: error(/Cannot copy non-copyable type 'S\[N\]' \(type argument 'N'/)
    print(t.x.k)


main()
