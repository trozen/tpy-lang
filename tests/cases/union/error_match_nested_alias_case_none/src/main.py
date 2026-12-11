# `case None` on a union whose member is itself a recursive alias is refused:
# that member may hold None (BUGS.md#nested-recursive-alias-test-refused).
from tpy import int32

type Inner[T] = T | list[Inner[T]]
type Outer = None | Inner[int32 | None] | list[Outer]


def kind(x: Outer) -> str:
    match x:
        case None:  # tpyc: error(/'case None:' on 'Outer' is not supported yet: its member 'Inner\[int32( \| None)?\]' is itself a recursive type alias/)
            return "none"
        case _:
            return "other"


def main() -> None:
    x: Outer = None
    print(kind(x))


main()
