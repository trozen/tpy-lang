# Macro-built rebindings in an async body across an await, a `with` body,
# a nested def's own body and its enclosing body, `__init__` and an
# `@error_return` body.
import asyncio

from bindmacros import to_assign
from fixtures import opt
from tpy import Own, ReturnException, error_return, int32


class Cm:
    def __enter__(self) -> int32:
        return 5

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


class Bad(Exception, ReturnException):
    pass


@error_return(Bad)
def twice(n: int32) -> int32:
    if n < 0:
        raise Bad()
    return n * 2


@to_assign
async def in_async() -> None:
    # Across an await: the old alias stays on the old list.
    r_a: list[int32] = [1]
    alias = r_a
    await asyncio.sleep(0)
    r_a = [2]  # tpyc: ok
    alias.append(3)
    print("async:", r_a, alias)


@to_assign
def in_with() -> None:
    # In a `with` body, from the `as` name.
    r_w = opt(1)
    with Cm() as c:
        r_w = opt(c + 1)  # tpyc: ok
    print("with:", r_w)


@to_assign
def in_nested(n: int32) -> None:
    # In a nested def's body, and in the enclosing body after the def.
    r_c: list[int32] = [n]

    def inner() -> Own[list[int32]]:
        r_i: list[int32] = [0]
        r_i = [n + 1]  # tpyc: ok
        return r_i
    alias = r_c
    r_c = inner()  # tpyc: ok
    alias.append(9)
    print("nested:", r_c, alias)


class Init:
    v: int32 | None

    @to_assign
    def __init__(self, n: int32) -> None:
        # In a constructor.
        r_v = opt(n)
        r_v = None  # tpyc: ok
        self.v = r_v


@to_assign
@error_return(Bad)
def in_error_return(n: int32) -> int32:
    # In an `@error_return` body, from a propagating call.
    r_x = twice(n)
    r_x = twice(r_x)  # tpyc: ok
    return r_x


def main() -> None:
    asyncio.run(in_async())
    in_with()
    in_nested(4)
    print("init:", Init(3).v)
    try:
        print("error_return:", in_error_return(3))
    except Bad:
        print("error_return: Bad")
