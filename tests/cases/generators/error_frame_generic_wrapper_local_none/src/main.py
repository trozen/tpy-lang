# A generator generic recursive-alias local aliasing a value, rebound to None:
# refused (BUGS.md#recursive-alias-local-fresh-rebind-rejects, frame twin).
from typing import Iterator
from tpy import int32

type MaybeTree[T] = None | T | list[MaybeTree[T]]


def seq(c: bool) -> Iterator[int32]:
    s0: MaybeTree[int32] = 42
    x = s0
    yield 0
    if c:
        x = None  # tpyc: error(/reseat\.borrow_source/)
    xs: list[MaybeTree[int32]] = []
    xs.append(x)
    yield len(xs)


def main() -> None:
    for n in seq(True):
        print(n)


main()
