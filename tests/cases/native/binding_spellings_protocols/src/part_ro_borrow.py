# A `@readonly` undecorated binding's protocol parameter at the
# borrowed-container check: the check reads the signature, not the
# argument's own members, so a writing and a reading `peek` both warn
# (TODO.md "one write record per executed call").
# A `@readonly` binding whose argument is reached through `self` keeps a
# writing receiver mutable. A `@readonly` protocol method writes no list it
# is handed: no warning at the call that forwards one to it.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Protocol
from tpy import int32, readonly
from tpy.extern import native
from part_closure import GrowRows, Peeks, ProtoReader


class ReadRows(list[int32]):
    @readonly
    def peek(self) -> int32:
        return len(self)


def borrow_writer(g: GrowRows) -> int32:
    r = ProtoReader()
    it = iter(g)
    # the member writes: the live iterator over `g` may be invalidated
    n = r.read_proto(g)  # tpyc: warning(/Passing borrowed container 'g' to non-readonly parameter 'p'/)
    # `it` is not read again: the write invalidated it
    del it
    return n


def borrow_reader(g: ReadRows) -> int32:
    r = ProtoReader()
    it = iter(g)
    # the member reads, but the check reads the signature: warned
    # (BUGS.md#borrow-warning-binding-reads-signature)
    r.read_proto(g)  # tpyc: warning(/Passing borrowed container 'g' to non-readonly parameter 'p'/)
    return next(it, 0)


class Inspects(Protocol):
    @readonly
    def inspect(self, xs: list[int32]) -> int32: ...


class Inspector:
    @readonly
    def inspect(self, xs: list[int32]) -> int32:
        return len(xs)


def run_inspect(s: Inspects, xs: list[int32]) -> int32:
    return s.inspect(xs)


def inspect_live(s: Inspects, xs: list[int32]) -> int32:
    it = iter(xs)
    # `Inspects.inspect` is `@readonly`: `xs` is not written, `it` stays
    # valid
    n = run_inspect(s, xs)  # tpyc: ok
    return n + next(it, 0)


class RowsHolder:
    rows: GrowRows

    def __init__(self) -> None:
        self.rows = GrowRows()

    def grow(self) -> int32:
        # the receiver stays mutable: the reader runs `self.rows.peek`
        return ProtoReader().read_proto(self.rows)  # tpyc: ok


def main() -> None:
    g = GrowRows()
    g.append(7)
    print("ro borrow: writer", borrow_writer(g), len(g))
    rr = ReadRows()
    rr.append(8)
    print("ro borrow: reader", borrow_reader(rr), len(rr))
    ys = [10, 20]
    print("ro borrow: protocol method", inspect_live(Inspector(), ys))
    ys.append(30)
    print("ro borrow: protocol method after", len(ys))
    h = RowsHolder()
    print("ro borrow: self", h.grow(), h.grow(), len(h.rows))
    h.rows.append(1)
    print("ro borrow: self after", len(h.rows))
