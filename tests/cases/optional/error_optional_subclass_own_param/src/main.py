# An `Own` parameter stores the object, so a `B | None` is refused, though a borrowing
# `A | None` takes it (BUGS.md#subclass-optional-at-base-optional-refused).
from tpy import Own


class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


def keep(v: Own[A | None]) -> None:
    print(v is None)


def f(p: B | None) -> None:
    keep(p)  # tpyc: error(/Type mismatch in argument 'v': expected A \| None, got B \| None/)


def main() -> None:
    f(B(1))


main()
