# `B | None` at `T = A | None` (BUGS.md#subclass-optional-at-base-optional-refused); the
# text doubles the None (BUGS.md#optional-type-argument-doubles-none-in-text).
class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


def missing[T](v: T | None) -> bool:
    return v is None


def f(p: B | None) -> None:
    print(missing[A | None](p))  # tpyc: error(/Type mismatch in argument 'v': expected A \| None \| None, got B \| None/)


def main() -> None:
    f(B(1))


main()
