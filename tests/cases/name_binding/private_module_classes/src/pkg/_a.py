from dataclasses import dataclass
from enum import Enum
from typing import Iterator, Protocol, runtime_checkable
from tpy import Own, ReturnException, dynamic, error_return, int32
# A macro of a private module, imported relatively.
from ._mac import tagged


class X:
    log: list[str]

    def __init__(self) -> None:
        self.log = ["a"]

    def tag(self) -> str:
        return "a"

    def only_a(self) -> int32:
        return len(self.log)

    def __eq__(self, other: "X") -> bool:
        return True

    @property
    def last(self) -> str:
        return "a:" + self.log[-1]

    def items(self) -> Iterator[str]:
        for entry in self.log:
            yield entry

    # Awaits a method declared after it.
    async def total(self) -> int32:
        return await self.grow() + 1

    async def grow(self) -> int32:
        self.log.append("grown")
        return len(self.log)


class Bag[T]:
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item

    def tag(self) -> str:
        return "bag a"


class Color(Enum):
    RED = 1
    BLUE = 2


class Outer:
    class Inner:
        log: list[str]

        def __init__(self) -> None:
            self.log = ["inner a"]

    @dataclass
    class Part:
        a: int32 = 1


class Named(Protocol):
    def name_a(self) -> str: ...


class Source[T](Protocol):
    def item_a(self) -> T: ...


@runtime_checkable
class Kind(Protocol):
    def kind_a(self) -> str: ...


@runtime_checkable
class Held[T](Protocol):
    def held(self) -> T: ...


@dynamic
class Shape(Protocol):
    def area(self) -> int32: ...


class Fault(Exception):
    pass


class Refused(Exception, ReturnException):
    pass


@error_return(Refused)
def checked(n: int32) -> int32:
    if n < 0:
        raise Refused()
    return n


@dataclass
class Rec:
    a: int32 = 1


@dataclass
class Plain:
    p: int32 = 1


@dataclass(frozen=True)
class Fixed:
    f: int32 = 1


class Rank:
    at: int32

    def __init__(self, at: int32) -> None:
        self.at = at

    def __eq__(self, other: "Rank") -> bool:
        return self.at == other.at

    def __lt__(self, other: "Rank") -> bool:
        return self.at < other.at


@tagged
class Marked:
    pass
