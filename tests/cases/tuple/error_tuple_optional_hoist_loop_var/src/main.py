# A for-head re-binding an existing tuple local that holds reference objects
# (here through Optional members) is refused, as its scalar twin is
# (BUGS.md#for-head-rebind-of-reference-local-rejected); CPython rebinds the local.
from tpy import int32


class T:
    x: int32
    def __init__(self, x: int32) -> None:
        self.x = x


def consume(p: tuple[T | None, T | None]) -> None:
    a, _ = p
    if a is not None:
        print(a.x)
    else:
        print("None")


def main() -> None:
    t1 = T(1)
    items: list[tuple[T | None, T | None]] = [(t1, None), (None, None)]

    last = items[0]
    for last in items:  # tpyc: error(/for-loop rebind of reference-type variable 'last' is not yet supported/)
        pass
    consume(last)


main()
