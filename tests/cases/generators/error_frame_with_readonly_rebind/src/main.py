# A generator with-as target over a readonly __enter__, rebound mutable
# -- refused as in a plain function (LANGUAGE_FEATURES.md "A declaration binds ...").
from typing import Iterator
from tpy import int32, readonly


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class RoCtx:
    p: P

    def __init__(self) -> None:
        self.p = P(1)

    def __enter__(self) -> readonly[P]:
        return self.p

    def __exit__(self, kind, value, tb) -> None:
        self.p.n += 10


def g(c: RoCtx) -> Iterator[int32]:
    other = P(7)
    with c as p:  # tpyc: error(/decl\.reseat_source/)
        yield 0
        p = other
        yield p.n


def main() -> None:
    for x in g(RoCtx()):
        print(x)


main()
