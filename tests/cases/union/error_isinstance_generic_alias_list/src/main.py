# isinstance on a generic recursive alias is refused, not decided statically
# (BUGS.md#isinstance-generic-recursive-alias-false).
from tpy import int32

type Tree[T] = T | list[Tree[T]]


def main() -> None:
    s: Tree[int32] = [1, 2]
    print(isinstance(s, list))  # tpyc: error(/isinstance/)


main()
