# An Optional type-parameter value returned as a @dynamic protocol gets the
# erasure refusal, not a readonly remedy that would only reach it
# (docs/LANGUAGE_FEATURES.md "not erased to a `@dynamic` protocol"; TODO.md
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


def fwd[T: Shape](s: readonly[T | None]) -> DynShape:
    # The subject: CPython returns the Sq.
    return s  # tpyc: error(/'s' \(type parameter 'T \| None'\) cannot be returned as @dynamic 'DynShape': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)


def main() -> None:
    print(fwd(Sq(3)).area())


main()
