# An operator in a default is admitted only where it folds to a constant
# (LANGUAGE_FEATURES "Default parameter and field values"): comparing two
# enum members does not fold, and no Final computes it either, so the default
# is refused with the constant text.
from enum import Enum


class E(Enum):
    A = 1
    B = 2


def same(b: bool = E.A == E.B) -> bool:  # tpyc: error(/Default parameter value must be a constant expression/)
    return b


def main() -> None:
    print(same())


main()
