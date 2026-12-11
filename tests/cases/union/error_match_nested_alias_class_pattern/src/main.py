# A class pattern on a union with a member that is itself a recursive alias is
# refused: the member may hold a list too (BUGS.md#nested-recursive-alias-test-refused).
from tpy import int32

type Inner[T] = T | list[Inner[T]]
type Outer = Inner[int32] | str | list[Outer]


def kind(x: Outer) -> str:
    match x:
        case list():  # tpyc: error(/a class pattern on 'Outer' is not supported yet: its member 'Inner\[int32( \| None)?\]' is itself a recursive type alias/)
            return "list"
        case _:
            return "other"


def main() -> None:
    x: Outer = "s"
    print(kind(x))


main()
