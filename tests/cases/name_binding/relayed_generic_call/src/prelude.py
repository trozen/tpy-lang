# Relays builtin generics, and defines generics and lists of its own.
from builtins import dict, list, set
from typing import Callable
from tpy import Array, Own, Ptr, Span, int32


class Buf[T, N: int]:
    items: list[T]

    def __init__(self, first: Own[T]) -> None:
        self.items = [first]


class Maker[T]:
    @staticmethod
    def doubled(n: int32) -> int32:
        return n * 2


class Cell:
    def __init__(self, n: int32) -> None:
        self.n = n

    def bump(self) -> int32:
        self.n += 1
        return self.n


def inc(n: int32) -> int32:
    return n + 1


def twice(n: int32) -> int32:
    return n * 2


fns: list[Callable[[int32], int32]] = [inc, twice]
cells = [Cell(1), Cell(5)]
named = {"int": Cell(7)}
