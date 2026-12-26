# `Enum` in a base list decides how a class is parsed, before a star above it is
# expanded: refused when the star binds the name (BUGS.md#star-enum-base-unknown).
from supply import *


class Color(Enum):  # tpyc: error(/'Enum' is bound by 'from supply import \*' \(line 3\), .*; write 'from enum import Enum'/)
    RED = 1


def main() -> None:
    print(Color.RED.value)


main()
