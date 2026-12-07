# A static-protocol parameter bound to a @dynamic protocol local is refused:
# nothing erases its argument's type to the @dynamic base yet (TODO.md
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


def fwd(s: Shape) -> int32:
    # The subject: CPython binds the Sq itself.
    d: DynShape = s  # tpyc: error(/'s' \(protocol 'Shape'\) cannot be bound as @dynamic 'DynShape': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)
    return d.area()


def main() -> None:
    print(fwd(Sq(3)))


main()
