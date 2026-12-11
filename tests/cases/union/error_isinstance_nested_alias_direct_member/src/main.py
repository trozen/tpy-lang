# isinstance against a direct member is refused too when another member is
# itself a recursive alias (BUGS.md#nested-recursive-alias-test-refused).
from tpy import int32

type Tree[T] = T | list[Tree[T]]
type U = bool | Tree[int32]


def f(x: U) -> bool:
    return isinstance(x, bool)  # tpyc: error(/isinstance\(\) on 'Tree\[int32\] \| bool' is not supported yet: its member 'Tree\[int32\]' is itself a recursive type alias/)


def main() -> None:
    print(f(True))


main()
