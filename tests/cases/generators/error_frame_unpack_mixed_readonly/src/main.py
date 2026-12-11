# A generator unpack target over a mutable element, later rebound readonly
# -- refused as in a plain function (LANGUAGE_FEATURES.md "A declaration binds ...").
from typing import Iterator
from tpy import int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def seq(t: tuple[P, P], r: readonly[P]) -> Iterator[int32]:
    a, b = t
    a.n = 5
    yield a.n
    a = r  # tpyc: error(/decl\.reseat_source/)
    yield a.n + b.n


def main() -> None:
    t = (P(1), P(2))
    for n in seq(t, P(9)):
        print(n)


main()
