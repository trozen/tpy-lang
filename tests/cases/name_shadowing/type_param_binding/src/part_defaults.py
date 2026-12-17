# `global` / `nonlocal` and bounds around a type parameter, and a
# default_factory spelled through an alias.
from builtins import list as Rows
from dataclasses import dataclass, field
from typing import Protocol
from tpy import int32


def T() -> int32:
    return 0


counter = 0


class Named(Protocol):
    def name(self) -> str: ...


class Cat:
    def name(self) -> str:
        return "cat"


# `global` and `nonlocal` of a name no type parameter binds
def bump[U](x: U) -> int32:
    global counter
    counter += 1  # tpyc: ok
    seen = 0

    def inner() -> None:
        nonlocal seen
        seen += 2  # tpyc: ok
    inner()
    return counter + seen


# a bound read through the type parameter's binding, also past a
# comprehension's and a nested def's own levels
def named[T: Named](x: T) -> str:
    def again() -> str:
        return x.name()  # tpyc: ok
    return again() + "".join([x.name() for _ in range(2)])  # tpyc: ok


# a default_factory through an import alias of the field's class builds it
@dataclass
class Shelf:
    xs: list[int32] = field(default_factory=Rows)  # tpyc: ok


def main() -> None:
    print("global/nonlocal", bump(1))
    print("bound", named(Cat()))
    shelf = Shelf()
    shelf.xs.append(4)
    print("default_factory", len(shelf.xs))
    print("module", T())
