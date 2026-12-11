# An arm the subject's declared members rule out is still refused when a
# recursive-alias member may hold what it tests
# (BUGS.md#nested-recursive-alias-test-refused).
from tpy import Own, int32

type Tree[T] = T | list[Tree[T]]


class A:
    def __init__(self) -> None:
        pass


def f(x: int32 | Tree[A]) -> str:
    match x:
        case A():  # tpyc: error(/a class pattern on '.*' is not supported yet: its member 'Tree\[A\]' is itself a recursive type alias/)
            return "A"
        case _:
            return "other"


def make() -> Own[Tree[A]]:
    return A()


def main() -> None:
    print(f(make()))


main()
