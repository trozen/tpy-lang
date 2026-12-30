from dataclasses import dataclass
from enum import Enum
from typing import Iterator, Protocol, runtime_checkable
from tpy import Own, ReturnException, dynamic, error_return, int32
from . import _a


class X:
    log: list[str]

    def __init__(self) -> None:
        self.log = ["b"]

    def tag(self) -> str:
        return "b"

    def only_b(self, other: _a.X) -> str:
        other.log.append("from b")
        return other.tag() + X().tag()

    def __eq__(self, other: "X") -> bool:
        return False

    @property
    def last(self) -> str:
        return "b:" + self.log[-1]

    def items(self) -> Iterator[str]:
        yield "first"
        for entry in self.log:
            yield entry

    async def total(self) -> int32:
        return await self.grow() + 100

    async def grow(self) -> int32:
        self.log.append("grown")
        return len(self.log)


class Bag[T]:
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item

    def tag(self) -> str:
        return "bag b"


class Color(Enum):
    RED = 7
    GREEN = 8


class Outer:
    class Inner:
        log: list[str]

        def __init__(self) -> None:
            self.log = ["inner b"]

    @dataclass
    class Part:
        b: int32 = 1


class Named(Protocol):
    def name_b(self) -> str: ...


class Source[T](Protocol):
    def item_b(self) -> T: ...


@runtime_checkable
class Kind(Protocol):
    def kind_b(self) -> str: ...


@dynamic
class Shape(Protocol):
    def sides(self) -> int32: ...


class Fault(Exception):
    pass


class Refused(Exception, ReturnException):
    pass


@error_return(Refused)
def checked(n: int32) -> int32:
    if n < 0:
        raise Refused()
    return n


# A dataclass whose base has its own name.
@dataclass
class Rec(_a.Rec):
    b: int32 = 2


@dataclass(frozen=True)
class Fixed(_a.Fixed):
    g: int32 = 2


# No dataclass, unlike `_a.Plain`.
class Plain:
    p: int32

    def __init__(self) -> None:
        self.p = 50
