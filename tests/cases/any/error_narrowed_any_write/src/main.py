# A narrowed `Any` is a readonly view of its payload: a write through it is
# refused (the `Any` loop binder is a copy the write would silently miss;
# LANGUAGE_FEATURES.md "Any", `isinstance(x, T)` narrowing).
from typing import Any


class Q:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def bump(self) -> None:
        self.n += 1


def bump_all(xs: list[Any]) -> None:
    for x in xs:
        if isinstance(x, Q):
            x.bump()  # tpyc: error(/Cannot call non-readonly method 'bump' on readonly reference/)


def main() -> None:
    xs: list[Any] = [Q(1)]
    bump_all(xs)


main()
