# A class body defining a nested enum and then a nested class of one name is
# refused at the later one, as a method defined twice is.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from enum import Enum


class Outer:
    class In(Enum):
        A = 1

    class In:  # tpyc: error(/Class 'In' defined twice in class 'Outer'/)
        def __init__(self) -> None:
            self.b = 2


def main() -> None:
    print(Outer.In().b)


main()
