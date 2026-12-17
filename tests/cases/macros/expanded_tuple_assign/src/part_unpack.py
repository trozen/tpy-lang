# A macro-built `a, b = b, a` (`ast.tuple_unpack`) lowers as the written
# swap does; each reference-type section writes through a swapped name after
# the swap, so a copy where Python aliases would show.
import asyncio
from typing import Iterator
from tpy import int32
from tuplemac import Make, add_swapper, quote_swap_before_last, swap_before_last


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


# The record the emitted def and the class-macro method swap.
class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


# Scalars.
@swap_before_last(a="a", b="b")
def scalars() -> None:
    a = 1
    b = 2
    print("swap_scalar", a, b)


# Lists: after the swap `a` is the list `y` names, so appending through `a`
# shows through `y`.
@swap_before_last(a="a", b="b", before=2)
def lists() -> None:
    x = [1]
    y = [2]
    a = x
    b = y
    a.append(10)
    print("swap_list", a, b, x, y)


# Records: `x` aliases `a`'s record before the swap and `b`'s after it, so
# the write through `a` after the swap shows through `b`'s old name only.
@swap_before_last(a="a", b="b", before=2)
def records() -> None:
    x = P(1)
    a = x
    b = P(2)
    a.n += 10
    print("swap_record", a.n, b.n, x.n)


# Constructor: a record swap, written through after it.
class Ctor:
    v: int32

    @swap_before_last(a="a", b="b", before=2)
    def __init__(self) -> None:
        x = P(5)
        a = x
        b = P(6)
        a.n += 10
        self.v = a.n * 100 + b.n * 10 + x.n


# Class macro: the added method swaps records.
@add_swapper
class Swapper:
    def __init__(self) -> None:
        pass


# Method: a record swap.
class Box:
    def __init__(self, tag: int32) -> None:
        self.tag = tag

    @swap_before_last(a="a", b="b", before=2)
    def swap(self) -> int32:
        a = P(3)
        b = P(4)
        a.n += 10
        return a.n * 10 + b.n


# Generator: a scalar swap.
@swap_before_last(a="a", b="b")
def gen() -> Iterator[int32]:
    a = 1
    b = 2
    yield a * 10 + b


# Async: a scalar swap.
@swap_before_last(a="a", b="b")
async def coro() -> int32:
    a = 1
    b = 2
    return a * 10 + b


# Numbering: a direct-bind unpack, a written swap and a quoted swap installed
# beside it each get their own temps.
@quote_swap_before_last
def numbering() -> None:
    a = 1
    b = 2
    c, d = 5, 6
    a, b = b, a
    print("numbering", a, b, c, d)


def main() -> None:
    scalars()
    lists()
    records()
    print("swap_method", Box(0).swap())
    print("swap_generator", list(gen()))
    print("swap_async", asyncio.run(coro()))
    numbering()
    print("swap_ctor", Ctor().v)
    print("swap_class_macro", Swapper().swap())
    # Emitted def: the builder's def swaps records.
    m = Make()
    r = m.swap_records()
    print("swap_emitted_def", r)
