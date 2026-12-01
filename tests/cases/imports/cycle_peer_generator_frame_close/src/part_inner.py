# The cycle's peer: a generator whose abandoned frame runs user code, and
# one whose frame holds nothing to close.
from typing import Iterator

import part_outer


def inner(n: int) -> Iterator[int]:
    try:
        for i in range(n):
            yield part_outer.scale(i)
    finally:
        print("frame close: inner finally")


def plain(n: int) -> Iterator[int]:
    for i in range(n):
        yield i
