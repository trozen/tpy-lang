# The protocols, conformers and helpers the sections share.
from typing import Protocol

from tpy import Own, ReturnException, ValueType, dynamic, int32, nocopy, readonly


@dynamic
class Shape(Protocol):
    @readonly
    def area(self) -> int32: ...

    def grow(self) -> None: ...


@dynamic
class Area(Protocol):
    @readonly
    def area(self) -> int32: ...


class Sq:
    s: int32

    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s

    def grow(self) -> None:
        self.s += 1


@nocopy
class Pinned:
    s: int32

    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s

    def grow(self) -> None:
        self.s += 1


class Dog(Shape):
    s: int32

    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s

    def grow(self) -> None:
        self.s += 1


class V(ValueType):
    s: int32

    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s


class VI(ValueType, Area):
    s: int32

    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s


class Bad(Exception, ReturnException):
    pass


class Ctx:
    def __enter__(self) -> int32:
        return 0

    def __exit__(self, et, ev, tb) -> None:
        pass


def make_sq(n: int32) -> Own[Sq]:
    return Sq(n)
