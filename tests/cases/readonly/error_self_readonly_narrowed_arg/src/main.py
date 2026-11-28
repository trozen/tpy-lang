# A receiver-only readonly method keeps its parameters' access: a readonly
# argument narrowed by isinstance does not pass as its mutable parameter.
# Rule: docs/LANGUAGE_FEATURES.md "`self: readonly[Self]`".
from typing import Self
from tpy import readonly


class A:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class B:
    m: int

    def __init__(self, m: int) -> None:
        self.m = m


class Src:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def poke(self: readonly[Self], out: A) -> None:
        out.n = self.n


def use(s: readonly[Src], x: readonly[A | B]) -> None:
    if isinstance(x, A):
        s.poke(x)  # tpyc: error(/Cannot pass readonly\[A\] as mutable A/)


def main() -> None:
    a = A(1)
    use(Src(9), a)
    print(a.n)


main()
