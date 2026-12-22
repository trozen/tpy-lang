# Function macros on every kind of def: `by_type` adds 10 to an int32 first
# local, keeps the body, and edits each body it kept before. Then nodes one
# macro leaves for the next.
import asyncio
from typing import Callable, Iterator

from tpy import int32, int64
from kmac import by_type, unchanged
from nmac import (add_size, assign_later, call_member, double_returned, empty,
                  fill_assigned, fill_else, keep_else, rebuild, refill, spell,
                  with_check, with_spell)


@by_type
def free() -> int32:
    n: int32 = 1
    return n


@by_type
def wide() -> int64:
    # An int64 local: the macro leaves it.
    n: int64 = 2
    return n


class Holder:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @by_type
    def method(self) -> int32:
        n: int32 = 3
        return n + self.n

    @property
    @by_type
    def prop(self) -> int32:
        n: int32 = 4
        return n + self.n

    @prop.setter
    @by_type
    def prop(self, value: int32) -> None:
        n: int32 = 5
        self.n = value + n


@by_type
def generator() -> Iterator[int32]:
    n: int32 = 6
    yield n
    yield n + 1


@by_type
async def coroutine() -> int32:
    n: int32 = 7
    await asyncio.sleep(0)
    return n


@by_type
def nested() -> int32:
    n: int32 = 8

    def inner(k: int32) -> int32:
        return k + n
    return inner(1)


# A macro that changes nothing hands over the same body, chained arms too.
@unchanged
def arms(n: int32) -> str:
    if n == 0:
        return "zero"
    elif n == 1:
        return "one"
    elif n == 2:
        return "two"
    else:
        return "many"


# An edit of a body the macro before left empty.
@refill
@empty
def refilled() -> int32:
    return 89


# One nested def in two functions, each with an `x` of its own type.
@with_check
def check_int(x: int32) -> bool:
    return False


@with_check
def check_str(x: str) -> bool:
    return False


def spell_str(x: str) -> str:
    return "str " + x


def spell_bool(x: bool) -> str:
    return f"bool {x}"


# One statement in two functions: the resolver call in it picks in each.
@with_spell
def spelled_str(x: str) -> str:
    return spell(x)


@with_spell
def spelled_bool(x: bool) -> str:
    return spell(x)


# A last def of the kind: every body above was edited by now.
@by_type
def last() -> int32:
    n: int32 = 9
    return n


@rebuild
class Rebuilt:
    x: int32 = int32(8)


@keep_else
def guarded(flag: bool) -> int32:
    if flag:
        return 1
    return 17


# `fill_else` edits the list `keep_else` kept of `guarded`.
@fill_else
def filler() -> None:
    pass


@double_returned
def doubled() -> int32:
    return 3


@add_size
def moved_into() -> Callable[[], int32]:
    xs = [1, 2, 3]
    return size


@fill_assigned
@assign_later
def assigned() -> int32:
    x = 0
    return x * 10 + y


class Sized:
    def size(self) -> int32:
        return 2


# The list is still used after `size` captures it, so this one copies it, with
# a warning: `sizes[0]()` is 4 where the closure would see 5 items in CPython.
# The warning's line is the quote's (BUGS.md#macro-fragment-diag-local-line).
@add_size
def copied_into(out: list[Callable[[], int32]]) -> int32:
    xs = [1, 2, 3, 4]
    xs.append(5)
    total = 0
    out.append(size)
    for x in xs:
        total += x
    return total


def main() -> None:
    print("function free", free(), wide())
    h = Holder()
    print("function method", h.method(), h.prop)
    h.prop = 100
    print("function setter", h.prop)
    print("function generator", list(generator()))
    print("function async", asyncio.run(coroutine()))
    print("function nested", nested(), last())
    print("function unchanged", arms(1), arms(9))
    print("function emptied", refilled())
    print("function nested def twice", check_int(1), check_str("a"))
    print("function statement twice", spelled_str("a"), spelled_bool(True))
    print("nodes rebuilt", Rebuilt().x)
    print("nodes field list", guarded(True), guarded(False))
    print("nodes node twice", doubled())
    sizes: list[Callable[[], int32]] = []
    print("nodes def twice", moved_into()(), copied_into(sizes), sizes[0]())
    print("nodes assignments", assigned())
    print("nodes call of attribute", call_member(Sized()))
