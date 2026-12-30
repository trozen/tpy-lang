# A protocol method's parameter `T` at `T = A | None` takes no `B | None`, B a subclass
# of A (BUGS.md#subclass-optional-at-base-optional-refused).
from typing import Protocol
from tpy import int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B(A):
    pass


class Sink[T](Protocol):
    def put(self, v: T) -> None: ...


class Count:
    def put(self, v: A | None) -> None:
        print(v is None)


def f(s: Sink[A | None], p: B | None) -> None:
    s.put(p)  # tpyc: error(/Type mismatch in argument 'v': expected A \| None, got B \| None/)


def main() -> None:
    f(Count(), B(1))


main()
