# A kept generator expression over a narrowed name, the name rebound after the
# last read of the kept value but on its line: what runs in between is judged
# by the order of the statements, not by their lines.
from typing import Iterable, Iterator
from tpy import int32


def relay(it: Iterable[int32]) -> Iterator[int32]:
    for v in it:
        yield v + 100


def straight(xs: list[int32], k: int32 | None) -> None:
    if k is None:
        return
    g = relay(x * k for x in xs)  # tpyc: ok
    # `k` is rebound only once `g` has been read to its end.
    print("straight", sum(g)); k = None
    print("straight", k)


straight([1, 2, 3], 2)
