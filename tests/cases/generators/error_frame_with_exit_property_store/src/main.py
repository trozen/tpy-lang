# A generator open past a `with` whose __exit__ hands the list it borrows to a
# property setter that writes it.
# (A documented restriction: docs/LANGUAGE_FEATURES.md, Generators.)
from typing import Iterator
from tpy import int32


def items(xs: list[int32]) -> Iterator[int32]:
    for x in xs:
        yield x


def first(g: Iterator[int32]) -> int32:
    for v in g:
        return v
    return -1


class Wipe:
    _l: list[int32]

    def __init__(self) -> None:
        self._l = []

    @property
    def p(self) -> list[int32]:
        return self._l

    @p.setter
    def p(self, v: list[int32]) -> None:
        v.clear()


helper = Wipe()


class M:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [1, 2, 3]

    def __enter__(self) -> "M":
        return self

    def __exit__(self, et, ev, tb) -> None:
        helper.p = self.xs


def outer() -> Iterator[int32]:
    m = M()
    with m:
        g = items(m.xs)  # tpyc: error(/cannot keep 'g' open past the 'with' block it is bound in: the block's exit may write 'm'/)
        yield first(g)
    yield first(g)


def main() -> None:
    print(list(outer()))


main()
