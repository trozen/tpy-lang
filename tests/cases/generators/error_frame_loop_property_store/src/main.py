# A generator open across loop passes, and a setter that clears the list it
# borrows: the message names the property.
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


class M:
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: list[int32]) -> None:
        v.clear()


def outer() -> Iterator[int32]:
    m = M()
    xs = [1, 2]
    for _ in range(2):
        g = items(xs)  # tpyc: error(/the loop calls 'p', which may write 'xs'/)
        yield first(g)
        # The setter's call may clear the list `g` borrows.
        m.p = xs


def main() -> None:
    print(list(outer()))


main()
