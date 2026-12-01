# A membership test reaching a class's `__contains__` runs user code, so a
# narrowing ends at the test as at the explicit call, at every parameter
# kind: `@pure` promises no writes to what it is passed, not that the code
# it runs (a global store, a raise) leaves the narrowing true. Iterating a
# named `@native` iterator runs code too (`walk_global`).
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator, Protocol
from tpy import int32, pure, readonly
from tpy.extern import native

G: int32 | None = 5


class Clearer(Protocol):
    def clear(self) -> bool: ...


class Cell:
    n: int32 | None

    def __init__(self) -> None:
        self.n = 5

    def clear(self) -> bool:
        self.n = None
        return True


@native("PureBagP")
class ProtoBag:
    def __init__(self) -> None: ...

    @pure
    def __contains__(self, c: Clearer) -> bool: ...


@native("PureBagC")
class CellBag:
    def __init__(self) -> None: ...

    @pure
    def __contains__(self, c: Cell) -> bool: ...


@native("PureBagR")
class RoProtoBag:
    def __init__(self) -> None: ...

    @pure
    def __contains__(self, c: readonly[Clearer]) -> bool: ...


@native("walk_impl")
def walk(xs: list[int32]) -> Iterator[int32]: ...


def walk_global(xs: list[int32]) -> None:
    if G is not None:
        for x in walk(xs):
            # each pull of the named binding's iterator ends the narrowing
            print("narrowing: native iterator", G + x)  # tpyc: warning(/Potential None access/)


def main() -> None:
    c = Cell()
    if c.n is not None:
        if c in ProtoBag():
            print("narrowing: protocol", c.n + 1)  # tpyc: warning(/Potential None access/)
    if c.n is not None:
        if c in CellBag():
            print("narrowing: record", c.n + 1)  # tpyc: warning(/Potential None access/)
    if c.n is not None:
        if c in RoProtoBag():
            print("narrowing: readonly protocol", c.n + 1)  # tpyc: warning(/Potential None access/)
    walk_global([1, 2])
