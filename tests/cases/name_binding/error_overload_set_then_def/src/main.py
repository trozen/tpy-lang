# A plain `def` after a complete overload set is a second definition.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from typing import overload


@overload
def g(x: int) -> int: ...
@overload
def g(x: str) -> str: ...
def g(x: int | str) -> int | str:
    return x


def g(x: int) -> int:  # tpyc: error(/'g' is already defined by a function on line 7/)
    return x


def main() -> None:
    print(g(1))


main()
