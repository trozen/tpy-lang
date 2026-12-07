# A protocol-bounded type-parameter value handed to a @dynamic protocol
# parameter is refused: its type is the instantiation's, which nothing erases
# to the @dynamic base yet (TODO.md "Erase a static-protocol or generic
# value to a @dynamic slot").
from typing import Protocol

from tpy import int32, dynamic, readonly


class Shape(Protocol):
    @readonly
    def area(self) -> int32: ...


@dynamic
class DynShape(Protocol):
    @readonly
    def area(self) -> int32: ...


class Sq:
    side: int32

    def __init__(self, side: int32) -> None:
        self.side = side

    @readonly
    def area(self) -> int32:
        return self.side * self.side


def use_ro(d: readonly[DynShape]) -> int32:
    return d.area()


def fwd[T: Shape](s: T) -> int32:
    # The subject: CPython passes the Sq on.
    return use_ro(s)  # tpyc: error(/'s' \(type parameter 'T'\) cannot be passed as @dynamic 'DynShape'/)


def main() -> None:
    print(fwd(Sq(3)))


main()
