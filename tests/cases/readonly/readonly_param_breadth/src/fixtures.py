# Types the sections share. `same` lets a protocol-typed parameter, which
# `is` does not compare yet, report whether it is the caller's object.
from typing import Protocol, Self
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w

    @readonly
    def width(self) -> int32:
        return self.w

    @readonly
    def same(self, other: Self) -> bool:
        return self is other


class HasW(Protocol):
    @readonly
    def width(self) -> int32: ...

    @readonly
    def same(self, other: P) -> bool: ...
