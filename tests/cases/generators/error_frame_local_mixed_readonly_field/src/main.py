# A generator local bound from a mutable field and later a readonly one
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


def g(r: readonly[H], h: H) -> Iterator[int32]:
    v = h.a
    v.n = 5
    yield v.n
    v = r.a  # tpyc: error(/decl\.reseat_source/)
    yield v.n


def main() -> None:
    for x in g(H(), H()):
        print(x)


main()
