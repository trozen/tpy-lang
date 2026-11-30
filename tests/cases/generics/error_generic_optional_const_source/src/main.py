# A generic `T | None` local holding a `readonly[T] | None` is the const
# trait form (`const C*` at a class `T`), which the mutable `T | None` result
# does not take: refused where it is returned.
from tpy import int32, readonly


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


def opt_ro[T](xs: readonly[list[T]]) -> readonly[T] | None:
    if len(xs) == 0:
        return None
    return xs[0]


def ro_then_none[T](ro_xs: readonly[list[T]]) -> T | None:
    p = opt_ro(ro_xs)
    p = None
    return p  # tpyc: error(/return.const_source/)


def main() -> None:
    print(ro_then_none([C(1)]) is None)


main()
