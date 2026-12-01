# Generators holding frames, beside the cycle peer's generators.
from typing import Iterator

import part_inner


def scale(x: int) -> int:
    return x * 10


def local_inner(n: int) -> Iterator[int]:
    try:
        for i in range(n):
            yield i
    finally:
        print("frame close: local finally")


def outer(n: int) -> Iterator[int]:
    for x in local_inner(n):  # tpyc: ok -- the frame holds a frame whose close runs user code
        yield x + 1


def main() -> None:
    for x in outer(3):
        print("frame close: outer first", x)
        break  # abandons outer, whose held frame runs its finally
    print("frame close: after outer")
    for x in part_inner.inner(3):
        print("frame close: inner first", x)
        break  # abandons the peer's generator directly
    print("frame close: after inner")
    total = 0
    for x in part_inner.inner(3):  # runs to the end: finally at exhaustion
        total += x + len(list(part_inner.plain(2)))
    print("frame close: total", total)
