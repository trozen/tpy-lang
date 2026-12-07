# A static-protocol parameter handed to a @dynamic protocol parameter whose
# type takes an Own argument is refused as without one (TODO.md "Erase a
# static-protocol or generic value to a @dynamic slot").
from typing import Protocol

from tpy import int32, dynamic, readonly, Own


class Shape(Protocol):
    @readonly
    def area(self) -> int32: ...


@dynamic
class DynShape[T](Protocol):
    @readonly
    def area(self) -> int32: ...


class Sq:
    side: int32

    def __init__(self, side: int32) -> None:
        self.side = side

    @readonly
    def area(self) -> int32:
        return self.side * self.side


def use_ro(d: readonly[DynShape[Own[Sq]]]) -> int32:
    return d.area()


def fwd(s: Shape) -> int32:
    # The subject: CPython passes the Sq on.
    return use_ro(s)  # tpyc: error(/'s' \(protocol 'Shape'\) cannot be passed as @dynamic 'DynShape\[Own\[Sq\]\]'/)


def main() -> None:
    print(fwd(Sq(3)))


main()
