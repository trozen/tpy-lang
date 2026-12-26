# `A | B` over two builtins is a type alias; a star that makes both names
# variables makes it an `|` of values, which the parser no longer sees.
from supply import *

either = int | str  # tpyc: error(/'int' on line 5 is read as a type, but 'from supply import \*' \(line 3\) binds it to 'supply.int'/)


def main() -> None:
    print(either)


main()
