# A @dispatch method's parameter `T` at `T = A | None` takes no `B | None`, B a
# subclass of A (BUGS.md#subclass-optional-at-base-optional-refused).
from tpy import dispatch, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B(A):
    pass


class Counter[T]:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @dispatch
    def count(self, v: T) -> None:
        self.n += 1
    @dispatch
    def count(self, v: T, k: int32) -> None:
        self.n += k


def f(c: Counter[A | None], p: B | None) -> None:
    c.count(p)  # tpyc: error(/No matching overload/)
    print(c.n)


def main() -> None:
    f(Counter[A | None](), B(1))


main()
