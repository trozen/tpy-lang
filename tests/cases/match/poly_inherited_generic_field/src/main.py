# A class pattern under a `@dynamic` protocol subject reads an inherited
# generic field at the type arguments the class gives its base: `Child`'s `v`
# is `Base[int]`'s, so `case Child(v=int())` matches.
from typing import Protocol
from tpy import Own, dynamic


@dynamic
class Root(Protocol):
    def tag(self) -> int: ...


class Base[T](Root):
    v: T

    def __init__(self, x: Own[T]) -> None:
        self.v = x

    def tag(self) -> int:
        return 1


class Child(Base[int]):
    pass


def f(x: Root) -> str:
    match x:
        case Child(v=int()):  # tpyc: ok
            return "int"
        case _:
            return "other"


def main() -> None:
    print(f(Child(7)))


main()
