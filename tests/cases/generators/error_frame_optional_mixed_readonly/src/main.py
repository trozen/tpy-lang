# A generator Optional local bound from a readonly param, later a fresh one
# -- refused as in a plain function (LANGUAGE_FEATURES.md "A declaration binds ...").
from typing import Iterator
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def g(h: readonly[A]) -> Iterator[int32]:
    x: A | None = h  # tpyc: error(/decl\.reseat_source/)
    yield 0
    x = A(5)
    yield x.n if x is not None else -1


def main() -> None:
    for n in g(A(2)):
        print(n)


main()
