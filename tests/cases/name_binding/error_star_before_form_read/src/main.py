# `tuple[...]` is parsed as the builtin's own form before the star above it is
# expanded: refused when the star binds the name to another class.
from supply import *


def first(t: tuple[int, int]) -> int:  # tpyc: error(/'tuple' on line 6 is read as 'builtins.tuple', but 'from supply import \*' \(line 3\) binds it to 'supply.tuple'/)
    return t[0]


def main() -> None:
    print(first((1, 2)))


main()
