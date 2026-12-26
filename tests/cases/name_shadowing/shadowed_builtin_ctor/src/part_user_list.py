# A user `def list()` shadows the builtin: `list()` at each annotated slot
# calls it (CPython does), the list it returns is shared, not copied. The type
# is spelled `builtins.list`: the bare name is the function here.
from __future__ import annotations

import asyncio
import builtins
from typing import Iterator

from tpy import Own, int32


def list() -> Own[builtins.list[int32]]:
    return [42]


class Holder:
    xs: builtins.list[int32]

    def __init__(self) -> None:
        # Field slot.
        self.xs = list()  # tpyc: ok


def make() -> Own[builtins.list[int32]]:
    # Return slot.
    return list()  # tpyc: ok


def count(xs: builtins.list[int32]) -> int32:
    xs.append(7)
    return len(xs)


def gen() -> Iterator[int32]:
    # Generator position.
    xs: builtins.list[int32] = list()  # tpyc: ok
    xs.append(1)
    yield len(xs)
    yield xs[0]


def outer() -> int32:
    # Nested function: `list` binds the enclosing function's def.
    def list() -> Own[builtins.list[int32]]:
        return [42, 43]

    def inner() -> Own[builtins.list[int32]]:
        xs: builtins.list[int32] = list()  # tpyc: ok
        return xs

    ys = inner()
    ys.append(5)
    return len(ys)


async def fill() -> Own[builtins.list[int32]]:
    # Async body: `list` still binds the module def across the frame.
    xs: builtins.list[int32] = list()  # tpyc: ok
    await asyncio.sleep(0)
    xs.append(8)
    return xs


def main() -> None:
    # Local slot.
    a: builtins.list[int32] = list()  # tpyc: ok
    a.append(1)
    print("user_list local:", a)
    r = make()
    r.append(2)
    print("user_list return:", r)
    # Argument slot.
    print("user_list arg:", count(list()))  # tpyc: ok
    h = Holder()
    h.xs.append(3)
    print("user_list field:", h.xs)
    print("user_list gen:", [v for v in gen()])
    print("user_list nested:", outer())
    f = asyncio.run(fill())
    f.append(9)
    print("user_list async:", f)
