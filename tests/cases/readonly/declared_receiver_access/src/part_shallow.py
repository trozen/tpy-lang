# `readonly` is shallow through a handle: a receiver-only method and its
# `@readonly` twin both write through Span / Ptr / `Any` parameters alike.
from typing import Any, Protocol, Self, cast
from tpy import Own, Ptr, Span, ValueType, int32, readonly


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Handle(ValueType):
    p: Ptr[Cell]

    def __init__(self, p: Ptr[Cell]) -> None:
        self.p = p


class Toucher(Protocol):
    @readonly
    def touch(self, h: Handle) -> int32: ...

    @readonly
    def take(self, h: Own[Handle]) -> int32: ...

    @readonly
    def fill(self, s: Span[int32]) -> None: ...

    @readonly
    def maybe(self, s: Span[int32] | None) -> int32: ...

    @readonly
    def either(self, u: int32 | Handle) -> int32: ...

    @readonly
    def unbox(self, o: Any) -> int32: ...

    # Met at the bound; a tuple holding a `Ptr` does not lower as an
    # argument or a subscript yet, so it is neither called nor read.
    @readonly
    def pair(self, t: tuple[Ptr[Cell], int32]) -> int32: ...


class Whole:
    def __init__(self) -> None:
        pass

    @readonly
    def touch(self, h: Handle) -> int32:
        h.p.n += 1
        return h.p.n

    @readonly
    def take(self, h: Own[Handle]) -> int32:
        h.p.n += 1
        return h.p.n

    @readonly
    def fill(self, s: Span[int32]) -> None:
        s[0] = 9

    @readonly
    def maybe(self, s: Span[int32] | None) -> int32:
        return 0 if s is None else 1

    @readonly
    def either(self, u: int32 | Handle) -> int32:
        if isinstance(u, Handle):
            u.p.n += 1
            return u.p.n
        return u

    @readonly
    def unbox(self, o: Any) -> int32:
        h = cast(Handle, o)
        h.p.n += 1
        return h.p.n

    @readonly
    def pair(self, t: tuple[Ptr[Cell], int32]) -> int32:
        return 0


class ReceiverOnly:
    def __init__(self) -> None:
        pass

    def touch(self: readonly[Self], h: Handle) -> int32:
        h.p.n += 1
        return h.p.n

    def take(self: readonly[Self], h: Own[Handle]) -> int32:
        h.p.n += 1
        return h.p.n

    def fill(self: readonly[Self], s: Span[int32]) -> None:
        s[0] = 9

    def maybe(self: readonly[Self], s: Span[int32] | None) -> int32:
        return 0 if s is None else 1

    def either(self: readonly[Self], u: int32 | Handle) -> int32:
        if isinstance(u, Handle):
            u.p.n += 1
            return u.p.n
        return u

    def unbox(self: readonly[Self], o: Any) -> int32:
        h = cast(Handle, o)
        h.p.n += 1
        return h.p.n

    def pair(self: readonly[Self], t: tuple[Ptr[Cell], int32]) -> int32:
        return 0


def run[T: Toucher](tag: str, r: T) -> None:
    c = Cell(1)
    # Each call writes the caller's `c` through the handle it is given.
    a = r.touch(Handle(c))  # tpyc: ok
    b = r.take(Handle(c))  # tpyc: ok
    d = r.either(Handle(c))  # tpyc: ok
    o: Any = Handle(c)
    e = r.unbox(o)  # tpyc: ok
    print("shallow", tag, "handle", a, b, d, e, c.n)
    xs = [1, 2]
    r.fill(xs)  # tpyc: ok
    print("shallow", tag, "span", xs[0], r.maybe(xs), r.maybe(None))


def main() -> None:
    run("whole", Whole())
    run("receiver", ReceiverOnly())
