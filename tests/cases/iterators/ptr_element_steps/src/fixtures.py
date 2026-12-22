from typing import Iterator
from tpy import Own, Ptr, int32


class Box:
    n: int32

    def __init__(self, n: int32):
        self.n = n


def ptrs(a: Box, b: Box) -> Own[list[Ptr[Box]]]:
    pa: Ptr[Box] = a
    pb: Ptr[Box] = b
    ps: list[Ptr[Box]] = []
    ps.append(pa)
    ps.append(pb)
    return ps


def bump(p: Ptr[Box]) -> None:
    if p is not None:
        p.n += 10


def each[T](xs: list[T]) -> Iterator[T]:
    for x in xs:
        yield x


def put[T](xs: list[T], i: int32, v: T) -> None:
    xs[i] = v
