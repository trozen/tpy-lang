# A binding call inside a closure writes the enclosing function's storage
# as the call outside it does: a captured parameter, `self`'s field and a
# loop variable stay mutable. A loop variable at a `@readonly` binding's
# protocol slot is written as its own member writes it. A closure handing a
# captured protocol parameter on forwards it as the direct call does.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Protocol
from tpy import int32, readonly
from tpy.extern import cpp_template, native


@native
def push_one(xs: list[int32]) -> int32: ...


class Peeks(Protocol):
    def peek(self) -> int32: ...


class GrowRows(list[int32]):
    def peek(self) -> int32:
        self.append(99)
        return len(self)


@native
class ProtoReader:
    def __init__(self) -> None: ...

    @readonly
    def read_proto(self, p: Peeks) -> int32: ...


class ReadPeek(list[int32]):
    @readonly
    def peek(self) -> int32:
        return len(self)


@cpp_template("{0}.peek()")
def run_peek(p: Peeks) -> int32: ...


def flat(p: Peeks) -> int32:
    return run_peek(p)


def nested(p: Peeks) -> int32:
    def inner() -> int32:
        # closure, forwarded protocol parameter: written through `Peeks`
        # only, as in `flat`
        return run_peek(p)  # tpyc: ok
    return inner()


def call_flat(r: ReadPeek) -> int32:
    return flat(r)


def call_nested(r: ReadPeek) -> int32:
    # `ReadPeek.peek` reads: `r` binds const, as for `call_flat`
    return nested(r)  # tpyc: ok


def captured_param(xs: list[int32]) -> int32:
    def inner() -> int32:
        # closure, captured parameter: `xs` stays mutable
        return push_one(xs)  # tpyc: ok
    return inner()


class Holder:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [1, 2]

    def via_closure(self) -> int32:
        def inner() -> int32:
            # closure, `self`'s field: the method stays mutable
            return push_one(self.xs)  # tpyc: ok
        return inner()


def captured_loop() -> int32:
    rows = [[1], [2]]
    total = 0
    for row in rows:
        def bump() -> int32:
            # closure, loop variable: `row` binds mutable
            return push_one(row)  # tpyc: ok
        total += bump()
    rows[0].append(5)
    return total + len(rows[0])


def ro_slot_loop() -> int32:
    r = ProtoReader()
    rows = [GrowRows()]
    total = 0
    for row in rows:
        # loop variable at a `@readonly` binding's protocol slot: its own
        # `peek` writes it, so `row` binds mutable
        total += r.read_proto(row)  # tpyc: ok
    rows[0].append(1)
    return total + len(rows[0])


def main() -> None:
    xs = [1, 2]
    print("closure: param", captured_param(xs), len(xs))
    xs.append(3)
    print("closure: param after", len(xs))
    h = Holder()
    print("closure: self", h.via_closure(), len(h.xs))
    print("closure: loop", captured_loop())
    print("closure: ro slot loop", ro_slot_loop())
    rp = ReadPeek()
    rp.append(4)
    print("closure: forward", call_flat(rp), call_nested(rp))
    rp.append(5)
    print("closure: forward after", call_flat(rp), call_nested(rp))
