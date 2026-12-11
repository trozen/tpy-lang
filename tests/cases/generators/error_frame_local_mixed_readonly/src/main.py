# A generator local bound from a mutable and later a readonly source
# -- refused as in a plain function (LANGUAGE_FEATURES.md "A declaration binds ...").
from typing import Iterator
from tpy import int32, readonly


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    a: P

    def __init__(self) -> None:
        self.a = P(1)


def g(r: readonly[P], h: H) -> Iterator[int32]:
    v = h.a
    v.n = 5
    yield v.n
    v = r  # tpyc: error(/decl\.reseat_source/)
    yield v.n


def main() -> None:
    for x in g(P(7), H()):
        print(x)


main()
