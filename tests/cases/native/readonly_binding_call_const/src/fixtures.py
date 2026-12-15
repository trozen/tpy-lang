# The argument types every section passes: two records and a @dynamic
# protocol with one implementation. All `@nocopy`, so a copy at a readonly
# call fails to compile.
from typing import Protocol
from tpy import dynamic, int32, nocopy, readonly


@nocopy
class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


@nocopy
class Q:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


@dynamic
class Shape(Protocol):
    @readonly
    def area(self) -> int32: ...


@nocopy
class Sq:
    s: int32

    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s
