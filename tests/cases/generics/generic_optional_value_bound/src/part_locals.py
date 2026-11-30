# A `ValueType`-bounded `T | None` local is `std::optional<T>` at every
# instantiation: bound by its concrete twin's rows at every position.
import asyncio
from typing import Iterator
from tpy import Own, ValueType, int32


class V(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def is_none[T: ValueType](x: T | None) -> bool:
    return x is None


def mk_opt[T: ValueType](x: T, c: bool) -> Own[T | None]:
    if c:
        return x
    return None


# A walrus hoisted out of its branch, bound to a parameter.
def walrus_param[T: ValueType](c: bool, o: T | None) -> bool:
    if c:
        r = is_none(m := o)  # the hoisted walrus binding  # tpyc: ok
    else:
        m = None
        r = True
    return r and (m is None)


# A walrus hoisted out of its branch, bound to a fresh call result.
def walrus_fresh[T: ValueType](c: bool, x: T) -> bool:
    if c:
        r = is_none(m := mk_opt(x, False))  # the hoisted walrus binding  # tpyc: ok
    else:
        m = None
        r = True
    return r and (m is None)


# A sync local declared from a fresh result, then reassigned.
def sync_local[T: ValueType](x: T, o: T | None) -> tuple[bool, bool]:
    m = mk_opt(x, True)  # the value Optional's declaration  # tpyc: ok
    first = m is None
    m = o  # tpyc: ok
    return first, m is None


# A generator frame local written across a suspension.
def frame_local[T: ValueType](x: T, o: T | None) -> Iterator[bool]:
    m = mk_opt(x, True)  # the frame field's first write  # tpyc: ok
    yield m is None
    m = o  # tpyc: ok
    yield m is None


# A declaration-only local written in one branch.
def decl_only[T: ValueType](x: T, c: bool) -> bool:
    m: T | None
    if c:
        m = x  # tpyc: ok
    else:
        m = None
    return m is None


async def tick() -> int32:
    return 1


# A coroutine frame local live across a suspension.
async def across_await[T: ValueType](x: T) -> str:
    m = mk_opt(x, True)  # tpyc: ok
    await tick()
    first = m is None
    m = None
    await tick()
    return f"{first} {m is None}"


def main() -> None:
    none_v: V | None = None
    some_v: V | None = V(3)
    print("walrus_param", walrus_param(True, none_v),
          walrus_param(True, some_v), walrus_param(False, none_v))
    print("walrus_fresh", walrus_fresh(True, V(3)), walrus_fresh(False, V(3)))
    print("sync_local", sync_local(V(3), none_v), sync_local(4, None))
    print("frame_local", list(frame_local(V(3), none_v)),
          list(frame_local(4, 5)))
    print("decl_only", decl_only(True, True), decl_only("s", False),
          decl_only(V(3), True))
    print("across_await", asyncio.run(across_await(V(3))),
          asyncio.run(across_await("str")), asyncio.run(across_await(False)))
