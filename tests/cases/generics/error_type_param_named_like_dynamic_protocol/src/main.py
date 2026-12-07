# A class type parameter named like a @dynamic protocol the class implements --
# here the parent of the protocol it declares -- is refused: the protocol is a
# C++ base class (BUGS.md#int-tparam-hidden-by-inherited-member).
from typing import Protocol

from tpy import Own, dynamic, int32


@dynamic
class Readable(Protocol):
    def n(self) -> int32: ...


@dynamic
class Reader(Readable, Protocol):
    def m(self) -> int32: ...


class HasN(Protocol):
    def n(self) -> int32: ...


class Impl(Reader):
    def n(self) -> int32:
        return 1

    def m(self) -> int32:
        return 2


class Seven:
    def n(self) -> int32:
        return 7


class Box[Readable: HasN](Impl):  # tpyc: error(/has the name of the protocol 'Readable' it implements/)
    def __init__(self, v: Own[Readable]) -> None:
        self.v = v


def main() -> None:
    print(Box[Seven](Seven()).v.n())


main()
