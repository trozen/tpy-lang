# The member value at further positions: a comprehension, a lambda, a
# generator and an async body, and a widening member (`int32` -> `int64`).
import asyncio
from typing import Callable, Iterator
from tpy import int32, int64
from fixtures import check

type W = int64 | list[W]


def wc(x: W | None) -> int32:
    if x is None:
        return 8
    return 11


def comprehension() -> None:
    # Each element's call builds its own temporary.
    print("comprehension", [check(0) for _ in range(2)])  # tpyc: ok


def in_lambda() -> None:
    f: Callable[[], int32] = lambda: check(0)  # tpyc: ok
    print("lambda", f())


def in_generator() -> Iterator[int32]:
    # A frame body passes the temporary as a plain body does.
    yield check(0)  # tpyc: ok


async def in_async() -> int32:
    return check(0)  # tpyc: ok


def widening() -> None:
    v = 3
    # The `int32` value widens into the `int64` member it lands in.
    print("widening", wc(v), wc(0))  # tpyc: ok


def main() -> None:
    comprehension()
    in_lambda()
    widening()
    print("generator", list(in_generator()))
    print("async", asyncio.run(in_async()))
