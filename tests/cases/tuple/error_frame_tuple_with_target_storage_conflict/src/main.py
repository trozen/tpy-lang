# A generator's tuple local bound to a fresh and a borrowing tuple and by a
# `with` target (BUGS.md#frame-tuple-mixed-binding-storage-rejects).
from typing import Iterator

from tpy import int32


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


class Opener:
    def __init__(self, b: Box) -> None:
        self.b = b  # tpyc: warning(/copies Box into field/)

    def __enter__(self) -> tuple[Box, int32]:
        return (self.b, 9)

    def __exit__(self, et, ev, tb) -> None:
        pass


def gen(b: Box) -> Iterator[int32]:
    t = (Box(1), 2)
    yield t[0].n
    t = (b, 3)  # tpyc: error(/'t' is bound both to a tuple holding a fresh object and to one borrowing an existing object, and lives across a suspension/)
    yield t[0].n
    with Opener(b) as t:
        yield t[1]


for v in gen(Box(5)):
    print("conflict", v)
