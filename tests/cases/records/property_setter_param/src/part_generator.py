# A generator held open past a property store: the store is the setter's call,
# so one that writes nothing the generator borrows leaves it open.
from typing import Iterator
from tpy import int32


def items(xs: list[int32]) -> Iterator[int32]:
    for x in xs:
        yield x


def first(g: Iterator[int32]) -> int32:
    for v in g:
        return v
    return -1


class M:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [1, 2, 3]

    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: list[int32]) -> None:
        print("setter", len(v))

    def __enter__(self) -> "M":
        return self

    def __exit__(self, et, ev, tb) -> None:
        self.p = [4, 5]


def past_exit() -> Iterator[int32]:
    m = M()
    with m:
        g = items(m.xs)  # tpyc: ok
        yield first(g)
    yield first(g)


def across_passes() -> Iterator[int32]:
    m = M()
    for _ in range(2):
        g = items(m.xs)  # tpyc: ok
        yield first(g)
        m.p = [4, 5]


def main() -> None:
    exited = list(past_exit())
    print("past exit", exited)
    passed = list(across_passes())
    print("across passes", passed)
