# A `**kwargs: Unpack[TD]` keyword is stored in the TypedDict, so a `B | None` is refused
# at its field `A | None` (BUGS.md#subclass-optional-at-base-optional-refused).
from typing import TypedDict, Unpack


class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


class D(TypedDict):
    v: A | None


def show(**kw: Unpack[D]) -> None:
    print("shown")


def f(p: B | None) -> None:
    show(v=p)  # tpyc: error(/Type mismatch in argument 'v': expected A \| None, got B \| None/)


def main() -> None:
    f(B(1))


main()
