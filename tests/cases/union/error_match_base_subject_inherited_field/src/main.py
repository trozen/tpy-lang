# A class sub-pattern under a base-class subject reads an inherited field at
# the type arguments the class gives its declaring base
# (BUGS.md#nested-recursive-alias-test-refused).
from tpy import Own

type Leaf[T] = T | list[Leaf[T]]


class A:
    pass


class Root:
    pass


class Base[T](Root):
    v: T

    def __init__(self, x: Own[T]) -> None:
        self.v = x


class Child(Base[A | Leaf[A]]):
    pass


def f(x: Root) -> str:
    match x:
        case Child(v=A()):  # tpyc: error(/a class pattern on 'A \| Leaf\[A\]' is not supported yet/)
            return "a"
        case _:
            return "other"


def main() -> None:
    t: Leaf[A] = A()
    print(f(Child(t)))


main()
