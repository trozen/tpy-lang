# Iteration steps over Ptr elements: a step hands the pointer over by value,
# and writes through it reach the caller's object.
from typing import Iterator, Self
from tpy import int32
from fixtures import Box, bump, ptrs
import part_frames
import part_inline_next


class ByLocal[T]:
    _data: list[T]
    _i: int32

    def __init__(self, data: list[T]):
        self._data = data
        self._i = 0

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> T:
        if self._i >= len(self._data):
            raise StopIteration
        v = self._data[self._i]
        self._i += 1
        # The element read into a local, then returned.
        return v


class Direct[T]:
    _data: list[T]
    _i: int32

    def __init__(self, data: list[T]):
        self._data = data
        self._i = 0

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> T:
        if self._i >= len(self._data):
            raise StopIteration
        self._i += 1
        return self._data[self._i - 1]


def gen_local[T](xs: list[T]) -> Iterator[T]:
    for i in range(len(xs)):
        v = xs[i]
        yield v


def main() -> None:
    a = Box(1)
    b = Box(2)
    ps = ptrs(a, b)
    for p in ByLocal(ps):
        bump(p)
    print("local", a.n, b.n)
    for p in Direct(ps):
        bump(p)
    print("direct", a.n, b.n)
    for p in gen_local(ps):
        bump(p)
    print("generator", a.n, b.n)
    for i, p in enumerate(ByLocal(ps)):
        bump(p)
    print("enumerate", a.n, b.n)
    # The copy warning here is BUGS.md#copy-warning-ptr-element-held.
    qs = list(ByLocal(ps))
    bump(qs[1])
    print("list", a.n, b.n)
    part_frames.main()
    part_inline_next.main()


main()
