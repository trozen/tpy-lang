# `A | B` over two names only a star binds parses as an `|` of values; where
# the star makes both types, the statement is refused.
from supply import *

either = int32 | int64  # tpyc: error(/'int32' is bound by 'from supply import \*' \(line 3\), .*; write 'from tpy import int32'/)


def show(x: either) -> None:
    print(x)


def main() -> None:
    show(1)


main()
