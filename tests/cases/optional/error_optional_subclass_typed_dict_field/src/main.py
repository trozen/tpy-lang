# A TypedDict field stores its value, so a `B | None` is refused at a field
# `A | None` (BUGS.md#subclass-optional-at-base-optional-refused).
from typing import TypedDict


class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


class D(TypedDict):
    v: A | None


def f(p: B | None) -> None:
    d = D(v=p)  # tpyc: error(/Type mismatch in argument 'v': expected A \| None, got B \| None/)
    print(d["v"] is None)


def main() -> None:
    f(B(1))


main()
