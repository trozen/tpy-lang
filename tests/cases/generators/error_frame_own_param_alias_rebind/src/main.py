# A generator local aliasing an Own parameter the body rebinds is refused: the
# rebind would overwrite the aliased object (BUGS.md#own-param-rebind-clobbers-alias).
from typing import Iterator

from tpy import Own, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def take(p: Own[P]) -> Own[P]:
    return p


def f(p: Own[P]) -> Iterator[int32]:
    x = p  # tpyc: error(/res\.alias_bind/)
    yield 0
    p = P(9)
    yield x.n
    kept = take(p)
    yield kept.n


def main() -> None:
    for n in f(P(3)):
        print(n)


main()
