# A `None` sub-pattern on a field whose recursive alias holds the type
# argument's None in its `T` slot is refused
# (BUGS.md#field-none-subpattern-type-arg-none-refused).
from tpy import Own

type Tree[T] = None | T | list[Tree[T]]


class Box:
    v: Tree[int | None]

    def __init__(self, v: Own[Tree[int | None]]) -> None:
        self.v = v


def f(b: Box) -> str:
    match b:
        case Box(v=None):  # tpyc: error(/a 'None' sub-pattern on 'Tree\[int \| None\]' is not supported yet: another of its members can itself be None/)
            return "none"
        case _:
            return "other"


def main() -> None:
    x: int | None = None
    t: Tree[int | None] = x
    print(f(Box(t)))


main()
