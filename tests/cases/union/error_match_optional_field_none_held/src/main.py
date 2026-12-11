# A `None` sub-pattern on an optional field whose value can itself be None (a
# recursive alias holding None) is refused (BUGS.md#nested-recursive-alias-test-refused).
from tpy import Own
from q import Tree


class Box:
    v: Tree | None

    def __init__(self, x: Own[Tree]) -> None:
        self.v = x


def f(b: Box) -> str:
    match b:
        case Box(v=None):  # tpyc: error(/a 'None' sub-pattern on 'Tree \| None' is not supported yet: the value 'Tree' it holds can itself be None/)
            return "none"
        case _:
            return "other"


def main() -> None:
    t: Tree = None
    print(f(Box(t)))


main()
