# A binding writes the caller's storage through what its parameter lends
# writable, as its TPy twin may: the caller's list stays mutable. A
# parameter lending nothing writable leaves it const.
# Through a protocol parameter the argument's own members answer (the TPy
# twin's rule): a list passed to `Sequence[Cell]` / `MutableSequence[int32]`,
# a record whose member or field the protocol writes, a view record with a
# `Span` field and a caller's iterator passed to `Iterator[Cell]` stay
# mutable; `readonly[Iterable[float]]` leaves the caller const.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterable, Iterator, MutableSequence, Protocol, Sequence
from tpy import Own, Span, ValueType, int32, readonly
from tpy.extern import native


@native
class Cell:
    v: int32


@native
def fill_ints(s: Span[int32]) -> None: ...


@native
class Peeker:
    def __init__(self) -> None: ...

    def peek(self, s: Span[readonly[Cell]]) -> int32: ...


@native
class Mutator:
    def __init__(self) -> None: ...

    def change(self, it: Iterator[Cell]) -> None: ...

    @native("fill")
    def fill(self, s: Span[Cell]) -> None: ...

    @native("count")
    def count(self, it: Iterator[int32]) -> int32: ...

    @native("size_of")
    def size_of(self, fs: Iterable[float]) -> int32: ...


def change_all(m: Mutator, xs: list[Cell]) -> None:
    # an Iterator[Cell] parameter: `xs` is written through the iterator
    m.change(iter(xs))  # tpyc: ok


def fill_all(m: Mutator, xs: list[Cell]) -> None:
    # a Span[Cell] parameter: `xs` is written through the view
    m.fill(xs)  # tpyc: ok


def count_ints(m: Mutator, ns: list[int32]) -> int32:
    # an Iterator[int32] parameter hands out copies: `ns` stays const
    return m.count(iter(ns))  # tpyc: ok


def count_floats(m: Mutator, fs: list[float]) -> int32:
    # an Iterable[float] parameter hands out copies: `fs` stays const
    return m.size_of(fs)  # tpyc: ok


def forward_fill(s: Span[int32]) -> None:
    # a TPy body forwarding its view to the writer
    fill_ints(s)  # tpyc: ok


def fill_list(ns: list[int32]) -> None:
    # the TPy body writes `ns` through the view: `ns` stays mutable
    forward_fill(ns)  # tpyc: ok


def peek_cells(p: Peeker, xs: list[Cell]) -> int32:
    # a Span[readonly[Cell]] parameter writes nothing: `xs` stays const
    return p.peek(xs)  # tpyc: ok


@native
def fill_owned(s: Own[Span[int32]]) -> None: ...


def fill_owned_list(xs: list[int32]) -> None:
    # an owned span still views the caller's list: `xs` stays mutable
    fill_owned(xs)  # tpyc: ok


def main() -> None:
    os_ = [1, 2]
    fill_owned_list(os_)
    print("lent: owned span", os_[0], os_[1])
    os_.append(3)
    print("lent: owned span after", len(os_))
    m = Mutator()
    xs = [Cell(1), Cell(2)]
    change_all(m, xs)
    print("lent: iterator", xs[0].v, xs[1].v)
    fill_all(m, xs)
    print("lent: span", xs[0].v, xs[1].v)
    print("lent: ints", count_ints(m, [1, 2, 3]))
    print("lent: float", count_floats(m, [1.0, 2.0]))
    ns = [1, 2]
    fill_list(ns)
    print("lent: span int", ns[0], ns[1])
    print("lent: readonly span", peek_cells(Peeker(), xs))
    main2()


class Bumpable(Protocol):
    def bump(self) -> None: ...


class HasCell(Protocol):
    cell: Cell


class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> None:
        self.n += 1


class CellBox:
    cell: Cell

    def __init__(self) -> None:
        self.cell = Cell(0)


class SpanRec(ValueType):
    s: Span[int32]

    def __init__(self, s: Span[int32]) -> None:
        self.s = s


@native
def bump_first(s: Sequence[Cell]) -> None: ...


@native
def zero_first(s: MutableSequence[int32]) -> None: ...


@native
def poke(b: Bumpable) -> None: ...


@native
def poke_cell(h: HasCell) -> None: ...


@native
def fill_rec(r: SpanRec) -> None: ...


@native
def take_one(it: Iterator[Cell]) -> int32: ...


@native("size_of")
def size_of(fs: readonly[Iterable[float]]) -> int32: ...


def seq(xs: list[Cell]) -> None:
    bump_first(xs)  # tpyc: ok


def mut_seq(ns: list[int32]) -> None:
    zero_first(ns)  # tpyc: ok


def bumped(c: Counter) -> None:
    poke(c)  # tpyc: ok


def field(b: CellBox) -> None:
    poke_cell(b)  # tpyc: ok


def view_rec(r: SpanRec) -> None:
    # a view record's `Span` field is written through (a record built over
    # a caller's list in the call itself does not lend it yet:
    # BUGS.md#value-record-view-arg-unlent)
    fill_rec(r)  # tpyc: ok


def own_iter(it: Iterator[Cell]) -> int32:
    # the caller's own iterator is advanced: `it` stays mutable
    return take_one(it)  # tpyc: ok


def ro_floats(fs: list[float]) -> int32:
    return size_of(fs)  # tpyc: ok


def main2() -> None:
    xs = [Cell(1)]
    seq(xs)
    ns = [7, 8]
    mut_seq(ns)
    c = Counter()
    bumped(c)
    b = CellBox()
    field(b)
    ms = [1, 2]
    view_rec(SpanRec(ms))
    print("lent2:", xs[0].v, ns[0], c.n, b.cell.v, ms[0], ms[1])
    print("lent2: iter", own_iter(iter(xs)), "floats", ro_floats([1.0]))
