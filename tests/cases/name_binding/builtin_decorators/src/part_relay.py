# The builtins the compiler handles itself, brought by a star of a star.
from relay import *


class Base:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def name(self) -> str:
        return "base"


class Child(Base):
    def __init__(self) -> None:
        super().__init__(4)  # the builtin `super`, taken from `relay`

    def both(self) -> str:
        return super().name() + "+child"

    @property
    def twice(self) -> int:
        return self.n * 2

    @staticmethod
    def one() -> int:
        return 1

    @classmethod
    def two(cls) -> int:
        return 2


def first(t: tuple[int, str]) -> int:
    return t[0]


def main() -> None:
    c = Child()
    print("relay:", c.n, c.both(), c.twice, Child.one(), Child.two())
    print("relay:", first((5, "a")), len("abc"), isinstance(c, Child))
