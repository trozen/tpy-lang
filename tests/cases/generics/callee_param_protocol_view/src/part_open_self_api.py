# The imported half of part_open_self: its generic calls bind the
# requirements first, at their own binders' receivers.
from typing import Protocol, Self
from tpy import int32


class Peer(Protocol):
    def peer(self, other: Self | None) -> int32: ...


def plain_peer[T: Peer](x: T) -> int32:
    return x.peer(None)


class Base(Protocol):
    def me(self) -> Self: ...


class HasA(Base, Protocol):
    def aaa(self) -> int32: ...


class HasB(Base, Protocol):
    def bbb(self) -> int32: ...


def via_a[T: HasA](x: T) -> int32:
    y = x.me()
    return y.aaa()
