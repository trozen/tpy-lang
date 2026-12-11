# A class sub-pattern on a field whose union has a recursive-alias member is
# refused (BUGS.md#nested-recursive-alias-test-refused).
from tpy import Own

type Tree[T] = T | list[Tree[T]]


class A:
    def __init__(self) -> None:
        pass


class Box:
    v: A | Tree[A]

    def __init__(self, x: Own[Tree[A]]) -> None:
        self.v = x


def f(b: Box) -> str:
    match b:
        case Box(v=A()):  # tpyc: error(/a class pattern on 'A \| Tree\[A\]' is not supported yet: its member 'Tree\[A\]' is itself a recursive type alias/)
            return "A"
        case _:
            return "other"


def main() -> None:
    t: Tree[A] = A()
    print(f(Box(t)))


main()
