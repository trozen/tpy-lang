# isinstance on a generic recursive alias whose type argument is None is
# refused (BUGS.md#isinstance-generic-recursive-alias-false).
from tpy import int32

type Tree[T] = T | list[Tree[T]]


def count(t: Tree[None]) -> int32:
    if isinstance(t, list):  # tpyc: error(/isinstance\(\) on 'Tree\[None\]' is not supported yet/)
        return 2
    return 1


def main() -> None:
    x: Tree[None] = [None]
    print(count(x))


main()
