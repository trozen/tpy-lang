# A readonly list's Optional element is readonly: passing it from a
# comprehension to a parameter that may mutate it is refused, as from a
# `for` loop (docs/READONLY_DESIGN.md).
from tpy import int32, nocopy, readonly


@nocopy
class P:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


def peek(p: P | None) -> int32:
    return -1 if p is None else p.x


def from_readonly(items: readonly[list[P | None]]) -> None:
    print([peek(v) for v in items])  # tpyc: error(/Cannot pass readonly\[P \| None\] as mutable P \| None/)


def main() -> None:
    from_readonly([P(1), None])


main()
