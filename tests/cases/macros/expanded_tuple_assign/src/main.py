# A function macro sees `a, b = 1, 2` as one tuple assignment, lowered after the last
# macro, as the same code written by hand is.
import asyncio
from typing import Iterator
from tpy import int32, int64
import part_edits
import part_unpack
from tuplemac import Make, add_reader, annotate_first, read_target, same


# Free function: the macro turns `2` into a read of `a` (prints 1 9).
@read_target
def free() -> None:
    a = 9
    a, b = 1, 2  # tpyc: ok
    print("free", a, b)


class Holder:
    v: int32

    # Constructor.
    @read_target
    def __init__(self) -> None:
        a = 9
        a, b = 1, 2  # tpyc: ok
        self.v = a * 10 + b

    # Method.
    @read_target
    def method(self) -> int32:
        a = 9
        a, b = 1, 2  # tpyc: ok
        return a * 10 + b


# Generator.
@read_target
def gen() -> Iterator[int32]:
    a = 9
    a, b = 1, 2  # tpyc: ok
    yield a
    yield b


# Async.
@read_target
async def coro() -> int32:
    a = 9
    a, b = 1, 2  # tpyc: ok
    return a * 10 + b


# Class macro: the added method's tuple assign reads a target.
@add_reader
class Reader:
    def __init__(self, n: int32) -> None:
        self.n = n


# The macro declares the first target's type on its lowered binding.
@annotate_first
def annotated() -> int64:
    x, y = 1, 2  # tpyc: ok
    return x * y


# Module level: a builder terminal is a tuple element, run in element order.
maker = Make()
gx, gy = maker.build(), 1  # tpyc: ok

# Module level: a builder method an `_` target discards runs, as a statement
# of its own would (prints 43 1).
adder = Make()
_, ux = adder.add(n=1), 1  # tpyc: ok
ub = adder.build()

# Module level: the call macro's expansion reads the first target (1 9).
ga = 9
ga, gb = 1, same(ga)  # tpyc: ok


# Function body: builder methods `_` targets discard run, as statements of
# their own would; the hand-written twin pins the output.
def discarded() -> int32:
    m = Make()
    _, x = m.add(n=10), 1  # tpyc: ok
    _, _ = m.add(n=20), m.add(n=30)  # tpyc: ok
    v = m.build()
    return v + x


def discarded_twin() -> int32:
    m = Make()
    m.add(n=10)
    x = 1
    m.add(n=20)
    m.add(n=30)
    v = m.build()
    return v + x


def main() -> None:
    free()
    print("ctor", Holder().v)
    print("method", Holder().method())
    print("generator", list(gen()))
    print("async", asyncio.run(coro()))
    print("class_macro", Reader(0).read())
    print("annotated", annotated())
    # Function body: a builder terminal as a tuple element.
    m = Make()
    x, y = m.build(), 2  # tpyc: ok
    print("builder_fn", x, y)
    print("builder_module", gx, gy)
    print("discard_fn", discarded(), discarded_twin())
    print("discard_module", ub, ux)
    print("module", ga, gb)
    # Emitted def: the builder's quoted body reads a target.
    e = Make()
    r = e.reads_target()
    print("emitted_def", r)
    part_unpack.main()
    part_edits.main()


main()
