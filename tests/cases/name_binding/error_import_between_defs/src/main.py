# `def`, an import of another object, then `def` again: refused at the
# import, the first second definition.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from math import ceil


def up(x: float) -> int:
    return 1


from math import ceil as up  # tpyc: error(/'from math import ceil as up' \(line 11\) rebinds 'up', which line 7 binds to its definition/)


def up(x: float) -> int:
    return 2


def main() -> None:
    print(up(1.5), ceil(1.5))


main()
