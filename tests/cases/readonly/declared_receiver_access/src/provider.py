# Types main.py reaches through a readonly receiver from another module.
from typing import Self, overload
from tpy import Span, SpanIter, int32, pure, readonly


class Gauge:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def read(self) -> int32:
        return self.n

    def tag(self) -> int32:
        return self.n

    def bump(self) -> None:
        self.n += 1


class Meter:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    # Declares the receiver alone readonly: `out` stays writable.
    def fill(self: readonly[Self], out: list[int32]) -> None:
        out.append(self.n)


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class CellBag:
    xs: list[Cell]

    def __init__(self) -> None:
        self.xs = [Cell(3), Cell(7)]

    def __span__(self) -> Span[readonly[Cell]]:
        return self.xs

    # Declared: an iteration lends the cells it steps through.
    @readonly
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())


class PlainBag:
    xs: list[Cell]

    def __init__(self) -> None:
        self.xs = [Cell(3), Cell(7)]

    def __span__(self) -> Span[readonly[Cell]]:
        return self.xs

    # Const only by inference: a result taken out of it is a copy.
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())


class Probe:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    # The `@pure` stub declares its variant's receiver readonly.
    @overload
    @pure
    def read(self, v: int32) -> int32: ...
    @overload
    def read(self, v: str) -> int32: ...

    def read(self, v: int32 | str) -> int32:
        return self.n

