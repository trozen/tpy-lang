# `first(xs) if c else None` at a ValueType record is refused by the
# lowering (BUGS.md#runtime-value-type-disagrees).
from tpy import int32, ValueType


class V(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def first[T](xs: list[T]) -> T | None:
    for x in xs:
        return x
    return None


def at_v(xs: list[V], c: bool) -> bool:
    y = first(xs) if c else None  # the ternary over the generic result  # tpyc: error(/expr\.ifexpr/)
    return y is None


def main() -> None:
    print(at_v([V(1)], True))


main()
