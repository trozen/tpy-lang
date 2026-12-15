# A comprehension variable shadows the builtin: `list()` in the element
# calls the variable's object (CPython does), not the builtin constructor.
from __future__ import annotations

from tpy import Own, int32


class Maker:
    def __call__(self) -> Own[list[int32]]:
        return [42]


def size(xs: list[int32]) -> int32:
    return len(xs)


def go[list](x: list) -> int32:
    def inner() -> int32:
        # Generator in a nested def of a generic: its target `list` binds
        # nearer than go's type parameter `list`, so `list()` calls it.
        return sum(size(list()) for list in [Maker()])  # tpyc: ok
    return inner()


def main() -> None:
    # Argument slot inside a comprehension whose target is `list`.
    print("comprehension:", [size(list()) for list in [Maker()]])  # tpyc: ok
    print("genexpr_type_param:", go(1))
