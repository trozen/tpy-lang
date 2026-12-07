# A parameter of a protocol over a type parameter handed to a @dynamic
# parameter is refused as the erasure (TODO.md "Erase a static-protocol
# or generic value to a @dynamic slot").
from typing import Protocol

from tpy import int32, dynamic, readonly


class Source[T](Protocol):
    @readonly
    def get(self) -> T: ...


@dynamic
class Dest(Protocol):
    @readonly
    def get(self) -> int32: ...


class Item:
    @readonly
    def get(self) -> int32:
        return 7


def use(d: readonly[Dest]) -> int32:
    return d.get()


def forward[T](s: Source[T]) -> int32:
    # The subject: CPython passes the Item on.
    return use(s)  # tpyc: error(/'s' \(protocol 'Source\[T\]'\) cannot be passed as @dynamic 'Dest': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)


def main() -> None:
    print(forward(Item()))


main()
