# The same import twice is one definition; a `def` of its name after them is
# the second, refused at the `def` once the imports are judged.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from math import ceil
from math import ceil


def ceil(x: float) -> int:  # tpyc: error(/'ceil' is already defined by 'from math import ceil' on line 4/)
    return 7


def main() -> None:
    print(ceil(1.5))


main()
