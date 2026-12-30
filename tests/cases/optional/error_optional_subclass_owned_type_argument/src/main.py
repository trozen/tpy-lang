# `T | None` at `T = Own[A]` stores the object, so a `B | None` is refused, though it is
# taken at `T = A` (BUGS.md#subclass-optional-at-base-optional-refused).
from tpy import Own, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class B(A):
    pass


def missing[T](v: T | None) -> bool:
    return v is None


def f(p: B | None) -> None:
    print(missing[Own[A]](p))  # tpyc: error(/Type mismatch in argument 'v': expected Own\[A\] \| None, got B \| None/)


def main() -> None:
    f(B(1))


main()
