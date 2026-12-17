# A generator Optional local declared mutable bound from a readonly param is
# refused at the binding, as in a plain function (LANGUAGE_FEATURES "Readonly
# locals"); `x: readonly[A] | None` is the escape.
from typing import Iterator
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def g(h: readonly[A]) -> Iterator[int32]:
    x: A | None = h  # tpyc: error(/Cannot pass readonly\[A\] as mutable A \| None in variable 'x'/)
    yield 0
    x = A(5)
    yield x.n if x is not None else -1


def main() -> None:
    for n in g(A(2)):
        print(n)


main()
