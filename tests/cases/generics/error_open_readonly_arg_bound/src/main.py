# A readonly[U] forwarded to a bound protocol meets it only by members a readonly receiver may run,
# as its concrete twin readonly[C] does (B1: the signature is the contract).
from typing import Protocol
from tpy import readonly, int32


class P(Protocol):
    def read(self) -> int32: ...


class C:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def read(self) -> int32:
        return self.n


def inner[T: P](v: T) -> int32:
    return v.read()


def outer[U: P](v: readonly[U]) -> int32:
    return inner(v)  # tpyc: error(/does not satisfy bound 'P'/)


def main() -> None:
    print(outer(C()))


main()
