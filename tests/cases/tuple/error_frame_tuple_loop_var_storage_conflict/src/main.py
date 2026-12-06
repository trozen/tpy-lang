# A generator's tuple local that a `for` also binds: the for-head rebinds an
# existing local holding reference objects, refused as its scalar twin is
# (BUGS.md#for-head-rebind-of-reference-local-rejected), before the frame field's storage
# conflict (BUGS.md#frame-tuple-mixed-binding-storage-rejects) is reached.
from typing import Iterator

from tpy import int32


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def gen(b: Box, pairs: list[tuple[Box, int32]]) -> Iterator[int32]:
    t = (Box(1), 2)
    yield t[0].n
    t = (b, 3)
    yield t[0].n
    for t in pairs:  # tpyc: error(/for-loop rebind of reference-type variable 't' is not yet supported/)
        yield t[1]


def main() -> None:
    for x in gen(Box(5), [(Box(7), 8)]):
        print("conflict", x)


main()
