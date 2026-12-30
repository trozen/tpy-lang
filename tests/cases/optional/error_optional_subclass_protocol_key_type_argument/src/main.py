# A protocol's subscript key `T` at `T = A | None` takes no `B | None`, B a subclass of A
# (BUGS.md#subclass-optional-at-base-optional-refused).
from typing import Protocol
from tpy import int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B(A):
    pass


class Keyed[T](Protocol):
    def __getitem__(self, k: T) -> int32: ...


class Table:
    def __getitem__(self, k: A | None) -> int32:
        return 0 if k is None else k.n


def f(s: Keyed[A | None], p: B | None) -> None:
    print(s[p])  # tpyc: error(/Type mismatch in argument 'k': expected A \| None, got B \| None/)


def main() -> None:
    f(Table(), B(1))


main()
