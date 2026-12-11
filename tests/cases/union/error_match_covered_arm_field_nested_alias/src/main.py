# An arm after an unguarded `case Box()` (which covers every Box) is still
# refused when its field sub-pattern tests a union with a recursive-alias
# member (BUGS.md#nested-recursive-alias-test-refused).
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
        case Box():
            return "box"
        case Box(v=A()):  # tpyc: error(/a class pattern on 'A \| Tree\[A\]' is not supported yet/)
            return "A"
        case _:
            return "other"


def main() -> None:
    t: Tree[A] = A()
    print(f(Box(t)))


main()
