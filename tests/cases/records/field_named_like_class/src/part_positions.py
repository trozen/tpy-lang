# Further reads of a field named like its class, each through the record's
# own C++ member: a protocol check, an exception field, a record with a field
# lacking a default, nested and generic records.
from typing import Protocol, runtime_checkable

from tpy import ReturnException, int32


@runtime_checkable
class HasR(Protocol):
    R: int32


class Other(Protocol):
    def n(self) -> int32: ...


class R:
    R: int32 = 7

    def n(self) -> int32:
        return 2


def check(item: Other) -> bool:
    if isinstance(item, HasR):  # the protocol requires the field `R`
        return True
    return False


class message(Exception, ReturnException):
    message: str = "bad"


class NonDef:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    def __del__(self) -> None:
        pass


class Held:
    Held: int32 = 7
    nd: NonDef  # no default: the record declares no constructor at all


def held_value(h: Held) -> int32:
    return h.Held


class Outer:
    class Inner:
        Inner: int32 = 6


class Box[T]:
    Box: T


def main() -> None:
    print("protocol:", check(R()))  # tpyc: ok
    print("exception:", message().message)  # tpyc: ok
    i = Outer.Inner()
    b: Box[int32] = Box()
    b.Box = 9  # tpyc: ok
    print("nested generic:", i.Inner, b.Box)
