# A field sub-pattern is refused at every instantiation of the generic record
# the subject holds, before one is picked (BUGS.md#nested-recursive-alias-test-refused).
from tpy import Own

type Tree[T] = T | list[Tree[T]]
type Leaf[T] = T | dict[str, Leaf[T]]


class A:
    def __init__(self) -> None:
        pass


class Box[T]:
    v: T

    def __init__(self, x: Own[T]) -> None:
        self.v = x


def f(x: Box[A] | Box[Tree[Leaf[A]]]) -> str:
    match x:
        case Box(v=A()):  # tpyc: error(/a class pattern on 'Tree\[Leaf\[A\]\]' is not supported yet: its member 'Leaf\[A\]' is itself a recursive type alias/)
            return "A"
        case _:
            return "other"


def leaf() -> Own[Leaf[A]]:
    return A()


def tree() -> Own[Tree[Leaf[A]]]:
    return leaf()


def main() -> None:
    print(f(Box(tree())))


main()
