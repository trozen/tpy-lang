# A class pattern on a match subject typed by a union of static protocols is
# refused as isinstance() is: the argument may or may not be of the class, and
# the body serves every argument type
# (BUGS.md#isinstance-generic-subject-dispatcher).
from typing import Protocol

from tpy import int32


class Shape(Protocol):
    def area(self) -> int32: ...


class Named(Protocol):
    def name(self) -> str: ...


class Sq:
    side: int32

    def __init__(self, side: int32) -> None:
        self.side = side

    def area(self) -> int32:
        return self.side * self.side


def kind(s: Shape | Named) -> str:
    match s:
        # The subject: CPython takes this arm for an Sq argument.
        case Sq():  # tpyc: error(/class pattern on 's' of protocol type '.*' against 'Sq' is not supported/)
            return "sq"
        case _:
            return "other"


def main() -> None:
    print(kind(Sq(3)))


main()
