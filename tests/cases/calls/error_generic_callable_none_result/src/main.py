# A `-> None` function at a generic callable slot binds `H` to `None`, as
# the explicit `g[None](show)` does, and is refused as that call is
# (BUGS.md#generic-none-callable-result-refused).
from typing import Callable

from tpy import int32


def show(i: int32) -> None:
    print(i)


def g[H](f: Callable[[int32], H]) -> int:
    xs: list[H] = []
    f(2)
    return len(xs)


print(g(show))  # tpyc: error(/'show' cannot be passed as Callable\[\[int32\], None\]/)
