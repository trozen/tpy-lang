# A `copy()` arm of a generic `T | None` ternary is refused, as in the
# concrete `C | None` twin: a class `T`'s result is a pointer with no slot
# for the copy (BUGS.md#generic-optional-rvalue-at-pointer-slot).
from tpy import copy, int32


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


def pick[T](x: T | None, c: bool) -> T | None:
    # the explicit copy as a ternary arm of the result
    return copy(x) if c else x  # tpyc: error(/expr\.ifexpr/)


def main() -> None:
    c = C(1)
    q = pick(c, True)
    if q is not None:
        q.n = 3
    print(c.n)


main()
