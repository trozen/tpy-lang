# A receiver-only method whose parameters already are what `@readonly` makes
# them meets a `@readonly` requirement and takes a readonly argument.
from typing import Protocol, Self, overload
from tpy import Ptr, Span, ValueType, auto_readonly, int32, readonly


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class RoHandle(ValueType):
    p: Ptr[readonly[Cell]]

    def __init__(self, p: Ptr[readonly[Cell]]) -> None:
        self.p = p


# A value record: readonly protects nothing in `Tag[Cell]`.
class Tag[T](ValueType):
    token: int32

    def __init__(self, token: int32) -> None:
        self.token = token


class Reader(Protocol):
    @readonly
    def total(self, xs: Span[readonly[int32]]) -> int32: ...

    @readonly
    def pair(self, p: tuple[int32, str]) -> int32: ...

    @readonly
    def cell(self, inp: tuple[Ptr[readonly[Cell]], int32]) -> int32: ...

    @readonly
    def peek(self, h: RoHandle) -> int32: ...

    @readonly
    def first(self, xs: Span[readonly[int32]] | None) -> int32: ...

    @readonly
    def tagged(self, t: Tag[Cell]) -> int32: ...


class Impl:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def total(self: readonly[Self], xs: Span[readonly[int32]]) -> int32:
        return self.k + xs[0]

    def pair(self: readonly[Self], p: tuple[int32, str]) -> int32:
        return self.k + p[0] + len(p[1])

    def cell(self: readonly[Self],
             inp: tuple[Ptr[readonly[Cell]], int32]) -> int32:
        return self.k

    def peek(self: readonly[Self], h: RoHandle) -> int32:
        return self.k + h.p.n

    def first(self: readonly[Self], xs: Span[readonly[int32]] | None) -> int32:
        return self.k if xs is None else self.k + 1

    def tagged(self: readonly[Self], t: Tag[Cell]) -> int32:
        return self.k + t.token

    # The stub declares this variant's receiver as a lone method's does.
    @overload
    def read(self: auto_readonly[Self], x: int32) -> int32: ...
    @overload
    def read(self, x: str) -> int32: ...
    def read(self, x: int32 | str) -> int32:
        return self.k


def through(r: readonly[Reader], xs: readonly[list[int32]]) -> int32:
    return r.total(xs)  # tpyc: ok


# `Impl` meets every requirement at the bound; `cell` is not called, as a
# tuple holding a `Ptr` does not lower as an argument yet.
def generic[T: Reader](r: readonly[T], xs: readonly[list[int32]],
                       p: tuple[int32, str]) -> int32:
    return r.total(xs) + r.pair(p)  # tpyc: ok


def handles[T: Reader](r: readonly[T], h: RoHandle,
                       xs: readonly[list[int32]]) -> int32:
    return r.peek(h) + r.first(xs) + r.first(None)  # tpyc: ok


def phantom[T: Reader](r: readonly[T]) -> int32:
    return r.tagged(Tag[Cell](5))  # tpyc: ok


def stub(i: readonly[Impl]) -> int32:
    return i.read(1)  # tpyc: ok


def main() -> None:
    i = Impl(10)
    print("unwritten protocol", through(i, [5]))
    print("unwritten generic", generic(i, [5], (1, "ab")))
    print("unwritten stub", stub(i), i.read("s"))
    c = Cell(3)
    print("unwritten handles", handles(i, RoHandle(c), [5]))
    print("unwritten phantom", phantom(i))
