# A `def` of a name an explicit import already defines is refused.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from math import sqrt


def sqrt(x: float) -> float:  # tpyc: error(/'sqrt' is already defined by 'from math import sqrt' on line 3/)
    return x


def main() -> None:
    print(sqrt(4.0))


main()
