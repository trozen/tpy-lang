# A readonly static-protocol parameter handed to a mutable @dynamic protocol
# parameter is refused as the erasure, not as a readonly strip (TODO.md
# "Erase a static-protocol or generic value to a @dynamic slot").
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


def use(d: DynShape) -> int32:
    return d.area()


def fwd(s: readonly[Shape]) -> int32:
    # The subject: CPython passes the Sq on.
    return use(s)  # tpyc: error(/'s' \(protocol 'Shape'\) cannot be passed as @dynamic 'DynShape': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)


def main() -> None:
    print(fwd(Sq(3)))


main()
