# An imported method returning a writable borrow of its receiver's list
# counts as writing it, so `len(b.items())` is refused in a frame's loop
# (BUGS.md#frame-loop-returned-borrow-counts-as-write).
from typing import Iterator
from part_lender import B


def walk(xs: list[int]) -> Iterator[int]:
    for x in xs:
        yield x


def look(b: B) -> int:
    return len(b.items())


def frame(b: B) -> Iterator[int]:
    for i in range(2):
        it = walk(b.xs)  # tpyc: error(/the loop calls 'look', which may write 'b'/)
        print(look(b))
        yield i


def main() -> None:
    for x in frame(B()):
        print(x)


main()
