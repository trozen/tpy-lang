# A `None` sub-pattern on a field whose union has a pointer member that can
# itself be None is refused (BUGS.md#nested-recursive-alias-test-refused).
from tpy import Own, Ptr, int32

type U = None | Ptr[int32] | list[U]


class Box:
    v: U

    def __init__(self, x: Own[U]) -> None:
        self.v = x


def f(b: Box) -> str:
    match b:
        case Box(v=None):  # tpyc: error(/a 'None' sub-pattern on '.*' is not supported yet: another of its members can itself be None/)
            return "none"
        case _:
            return "other"


def main() -> None:
    u: U = None
    print(f(Box(u)))


main()
