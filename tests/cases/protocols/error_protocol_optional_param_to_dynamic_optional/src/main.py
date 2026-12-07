# An Optional static-protocol parameter handed to an Optional readonly
# @dynamic parameter is refused as the erasure, not with the generic
# protocol-conformance text (docs/LANGUAGE_FEATURES.md "not erased to a
# `@dynamic` protocol"; TODO.md "Erase a static-protocol or generic value
# to a @dynamic slot").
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


def use_opt(d: readonly[DynShape] | None) -> int32:
    if d is None:
        return 0
    return d.area()


def fwd(s: Shape | None) -> int32:
    # The subject: CPython passes the Sq (or None) on.
    return use_opt(s)  # tpyc: error(/'s' \(protocol 'Shape \| None'\) cannot be passed as @dynamic 'DynShape': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)


def main() -> None:
    print(fwd(Sq(3)))


main()
