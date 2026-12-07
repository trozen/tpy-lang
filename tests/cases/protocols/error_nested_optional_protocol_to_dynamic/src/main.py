# A static-protocol value under nested wrappers (`Own[Shape | None] | None`)
# is refused at a @dynamic slot like a bare `Shape` (docs/LANGUAGE_FEATURES.md
# "not erased to a `@dynamic` protocol"; TODO.md "Erase a static-protocol or
# generic value to a @dynamic slot").
from typing import Protocol

from tpy import Own, dynamic, int32, readonly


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


def accept(d: readonly[DynShape]) -> int32:
    return d.area()


def f(s: Own[Shape | None] | None) -> int32:
    # The subject: CPython passes the Sq on and prints 9.
    return accept(s)  # tpyc: error(/'s' \(protocol 'Own\[Shape \| None\] \| None'\) cannot be passed as @dynamic 'DynShape': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)


def main() -> None:
    print(f(Sq(3)))


main()
