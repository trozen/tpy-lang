# A `B | None` at a method parameter `T` of a class instantiated at `A | None`, B a
# subclass of A, is refused (BUGS.md#subclass-optional-at-base-optional-refused).
from tpy import int32


class A:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


class B(A):
    pass


class Counter[T]:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def count(self, v: T) -> None:
        self.n += 1


def f(c: Counter[A | None], p: B | None) -> None:
    c.count(p)  # tpyc: error(/Type mismatch in argument 'v': expected A \| None, got B \| None/)
    print(c.n)


def main() -> None:
    f(Counter[A | None](), B(1))


main()
