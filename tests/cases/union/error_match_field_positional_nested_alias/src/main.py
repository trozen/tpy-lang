# A positional field sub-pattern on a union with a recursive-alias member is
# refused like the keyword one (BUGS.md#nested-recursive-alias-test-refused).
from dataclasses import dataclass

type Tree[T] = T | list[Tree[T]]


class A:
    def __init__(self) -> None:
        pass


# The dataclass sets `__match_args__`, which a positional sub-pattern reads.
@dataclass
class Box:
    v: A | Tree[A]


def f(b: Box) -> str:
    match b:
        case Box(A()):  # tpyc: error(/a class pattern on 'A \| Tree\[A\]' is not supported yet/)
            return "A"
        case _:
            return "other"


def main() -> None:
    t: Tree[A] = A()
    print(f(Box(t)))


main()
