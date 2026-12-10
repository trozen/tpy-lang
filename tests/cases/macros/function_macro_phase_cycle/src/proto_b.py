# Import-cycle peer of `proto_a`: declares the protocols `Child` and
# `Grand` inherit.
from typing import Protocol
from tpy import int32
from proto_a import touch


class Base(Protocol):
    def f(self) -> int32: ...


class Top(Protocol):
    def g(self) -> int32: ...


class Mid(Top, Protocol):
    def h(self) -> int32: ...


def bump() -> int32:
    return touch()
