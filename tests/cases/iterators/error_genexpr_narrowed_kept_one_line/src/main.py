# A kept generator expression reads a narrowed name that the same tuple
# unpacking rebinds: refused, as when the rebind is a statement of its own.
from typing import Iterator
from tpy import int32


def relay(it: Iterator[int32]) -> Iterator[int32]:
    for v in it:
        yield v


def mk(n: int32) -> int32 | None:
    return None if n == 0 else n


def f(xs: list[int32], k: int32 | None, n: int32) -> None:
    if k is None:
        return
    # `k` is rebound before `g` is pulled, and may be None by then.
    g, k = relay(x * k for x in xs), mk(n)  # tpyc: error(/'k' is narrowed here, but this generator expression is kept past the statement/)
    print(sum(g))


f([1, 2, 3], 2, 0)
