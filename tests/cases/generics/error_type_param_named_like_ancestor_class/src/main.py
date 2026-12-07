# A class type parameter named like an ancestor class is refused: in C++ the
# ancestor's class name would replace the parameter
# (BUGS.md#int-tparam-hidden-by-inherited-member).
from typing import Protocol

from tpy import Own, dynamic, int32


@dynamic
class Who(Protocol):
    def n(self) -> int32: ...


class Ancestor(Who):
    def n(self) -> int32:
        return 41


class Child(Ancestor):
    def n(self) -> int32:
        return 7


class Parent(Ancestor):
    pass


class Box[Ancestor: Who](Parent):  # tpyc: error(/has the name of the class 'Ancestor' it inherits from/)
    def __init__(self, v: Own[Ancestor]) -> None:
        self.v = v

    def get(self) -> int32:
        return self.v.n()


def main() -> None:
    print(Box[Child](Child()).get())


main()
