# A repeated generator unpack target binding a readonly, then a mutable element
# -- refused; the plain function still compiles it (BUGS.md#unpack-repeated-target-first-element-type).
from typing import Iterator
from tpy import int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def seq(t: tuple[readonly[P], P]) -> Iterator[int32]:
    a, a = t  # tpyc: error(/decl\.reseat_source/)
    yield 0
    yield a.n


def main() -> None:
    for n in seq((P(1), P(2))):
        print(n)


main()
