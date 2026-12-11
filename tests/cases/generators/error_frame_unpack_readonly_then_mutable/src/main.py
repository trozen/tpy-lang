# A generator unpack target over a readonly element, rebound mutable
# -- refused as in a plain function (LANGUAGE_FEATURES.md "A declaration binds ...").
from typing import Iterator
from tpy import int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def g(t: readonly[tuple[P, P]], d: P) -> Iterator[int32]:
    a, b = t  # tpyc: error(/decl\.reseat_source/)
    yield a.n + b.n
    a = d
    a.n = 5
    yield d.n


def main() -> None:
    for n in g((P(1), P(3)), P(2)):
        print(n)


main()
