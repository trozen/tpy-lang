# Operand order: an operand that writes needs every other operand to be
# order-free (a literal, which reads no storage). The refused shapes compile
# but never run (they would read a moved or replaced container).
from tpy import Span, int32, readonly
from fixtures import grow, grow_maps, grow_rows, sink_bytes, sink_char, sink_int, sink_view, tick
from part_borrowed import Holder

LABEL = "abcdef"


def swap_items(h: Holder) -> int32:
    h.items = [4, 5, 6]
    return 2


# element_store: `rows[0][0] = ...` with a value that grows `rows`
def element_store(rows: list[list[int32]]) -> None:  # tpyc: mir(uncovered /order-sensitive eager operands/)
    rows[0][0] = grow_rows(rows)


# setitem_store: a dict element's `__setitem__` with a value that grows `rows`
def setitem_store(rows: list[dict[str, int32]]) -> None:  # tpyc: mir(uncovered /order-sensitive eager operands/)
    rows[0]["k"] = grow_maps(rows)


# method_receiver: a method call's receiver beside an argument that grows `rows`
def method_receiver(rows: list[dict[str, int32]]) -> int32:  # tpyc: mir(uncovered /order-sensitive eager operands/)
    return rows[0].pop("k", grow_maps(rows))


# slice_receiver: a field sliced into a Span whose bound replaces the field
def slice_receiver(h: Holder) -> None:  # tpyc: mir(uncovered /order-sensitive eager operands/)
    sp: Span[int32] = h.items[0:swap_items(h)]
    print("slice_receiver:", sp)


# slice_literal: the same slice with literal bounds, then printed
def slice_literal(h: Holder) -> None:  # tpyc: mir(covered)
    sp: Span[readonly[int32]] = h.items[0:2]
    print("slice_literal:", sp)  # tpyc: ok


# name_receiver: a plain-name receiver beside a bound that grows it; the name binds
# without a read, so the slice views the list `tick` grew, as CPython slices it
def name_receiver(xs: list[int32]) -> None:  # tpyc: mir(covered)
    sp: Span[readonly[int32]] = xs[0:tick(xs)]
    print("name_receiver:", sp)


# local_str_receiver: a local str sliced beside a writing bound; only a walrus
# rebinds a local, and a str is immutable, so the slice reads what CPython reads
def local_str_receiver(xs: list[int32]) -> None:  # tpyc: mir(covered)
    s = "abcdef"
    print("local_str_receiver:", s[tick(xs):])


# global_receiver: a module global sliced beside a writing bound; a call may
# rebind a global, so the receiver is order-sensitive
def global_receiver(xs: list[int32]) -> None:  # tpyc: mir(uncovered /order-sensitive eager operands/)
    print("global_receiver:", LABEL[tick(xs):])


# slice_lower: a field sliced with a writing lower bound beside a literal upper
def slice_lower(h: Holder) -> None:  # tpyc: mir(uncovered /order-sensitive eager operands/)
    sp: Span[readonly[int32]] = h.items[swap_items(h):3]
    print("slice_lower:", sp)


# int_order: an int literal beside a writing argument
def int_order(xs: list[int32]) -> None:  # tpyc: mir(covered)
    sink_int(3, tick(xs))  # tpyc: ok


# bytes_order: a bytes literal beside a writing argument
def bytes_order(xs: list[int32]) -> None:  # tpyc: mir(covered)
    sink_bytes(b"ab", tick(xs))  # tpyc: ok


# view_order: a str literal converted to a StrView parameter beside a writing argument
def view_order(xs: list[int32]) -> None:  # tpyc: mir(covered)
    sink_view("cd", tick(xs))  # tpyc: ok


# char_order: a char literal beside a writing argument
def char_order(xs: list[int32]) -> None:  # tpyc: mir(covered)
    sink_char('e', tick(xs))  # tpyc: ok


# binop_order: a str literal beside a concatenated operand that writes
def binop_order(xs: list[int32]) -> None:  # tpyc: mir(covered)
    print("binop_order:", "x" + str(grow(xs)))  # tpyc: ok


def main() -> None:
    slice_literal(Holder())
    name_receiver([1, 2])
    local_str_receiver([1])
    xs = [1]
    int_order(xs)
    bytes_order(xs)
    view_order(xs)
    char_order(xs)
    binop_order([1])
    print("order:", xs)
