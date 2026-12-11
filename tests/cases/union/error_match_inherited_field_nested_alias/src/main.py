# A class sub-pattern on an inherited field reads it at the type arguments the
# subclass gives the declaring class: here a union with a recursive-alias
# member, refused (BUGS.md#nested-recursive-alias-test-refused).
from tpy import Own

type Leaf[T] = T | list[Leaf[T]]


class A:
    pass


class Base[T]:
    v: T

    def __init__(self, x: Own[T]) -> None:
        self.v = x


class Child[T](Base[A | Leaf[A]]):
    pass


class Noise:
    pass


def f(x: Child[A] | Noise) -> str:
    match x:
        case Child(v=A()):  # tpyc: error(/a class pattern on 'A \| Leaf\[A\]' is not supported yet/)
            return "a"
        case _:
            return "other"


def main() -> None:
    t: Leaf[A] = [A()]
    print(f(Child[A](t)))


main()
