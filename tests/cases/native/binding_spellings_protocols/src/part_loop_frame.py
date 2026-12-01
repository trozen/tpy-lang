# A frame kept open across loop passes beside a binding call: the loop
# check reads the binding's signature, so a binding call at a protocol slot
# not spelled `readonly[...]` is refused beside an open frame, for its TPy
# twin too (error_binding_loop_frame_peek, error_binding_loop_frame_declared).
# A `readonly[...]` slot reads only. A subscript's key is not asked: the
# loop check reads only the receiver of the subscript's `__getitem__`
# (`outer_key`). A builtin consuming the generator a loop iterates is not
# a frame kept open (`drain_inside`). Constructing a class through a bare
# `@native` `@pure` `__init__` runs no code of the argument's
# (`outer_ctor`).
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator, Protocol
from tpy import int32, pure, readonly
from tpy.extern import cpp_template, native
from part_protocols import GrowRows, PeekRows, Peeks


@pure
@cpp_template("(static_cast<void>({0}), 1)")
def look(p: readonly[Peeks]) -> int32: ...


def items(xs: PeekRows) -> Iterator[int32]:
    for x in xs:
        yield x


class Toucher(Protocol):
    def touch(self) -> int32: ...


@native
class KeyBag:
    def __init__(self) -> None: ...

    @readonly
    @native("key_get")
    def __getitem__(self, p: Toucher) -> int32: ...


class TouchRows(list[int32]):
    def touch(self) -> int32:
        self.append(99)
        return len(self)


def touch_items(xs: TouchRows) -> Iterator[int32]:
    for x in xs:
        yield x


def outer_key(xs: TouchRows) -> Iterator[int32]:
    bag = KeyBag()
    for _ in range(2):
        g = touch_items(xs)
        yield next(g, 0)
        # the key's `touch` grows `xs` beside the open `g`, unwarned: the
        # loop check reads only the subscript's receiver, and the `@readonly`
        # binding declares no write to the borrowed-container warning
        # (BUGS.md#implicit-dunder-args-unchecked)
        yield bag[xs]  # tpyc: ok


@native
class Taker:
    @native
    @pure
    def __init__(self, xs: Toucher) -> None: ...


def outer_ctor(xs: TouchRows) -> Iterator[int32]:
    for i in range(2):
        g = touch_items(xs)
        yield next(g, 0)
        # a bare `@native` `@pure` constructor does not run `xs.touch`,
        # so `g` may stay open across passes
        t = Taker(xs)  # tpyc: ok
        yield i


def outer_readonly(xs: PeekRows) -> Iterator[int32]:
    arg: PeekRows | GrowRows = xs
    for i in range(2):
        g = items(xs)
        yield next(g, 0)
        if isinstance(arg, PeekRows):
            # `readonly[Peeks]` reads whatever the declared union's
            # `GrowRows.peek` would do
            yield look(arg)  # tpyc: ok


def gen5() -> Iterator[int32]:
    for i in range(5):
        yield i


def drain_inside() -> None:
    g = gen5()
    for a in g:
        # `sum` drains the generator the loop iterates: no frame is kept
        # open across passes, so nothing is refused
        print("loop frame: drained", a, sum(g))  # tpyc: ok


def main() -> None:
    xs = PeekRows()
    xs.append(8)
    print("loop frame: readonly", list(outer_readonly(xs)))
    xs.append(9)
    print("loop frame: readonly after", len(xs))
    ts = TouchRows()
    ts.append(1)
    print("loop frame: subscript key", list(outer_key(ts)), len(ts))
    cs = TouchRows()
    cs.append(8)
    print("loop frame: native ctor", list(outer_ctor(cs)), len(cs))
    drain_inside()
