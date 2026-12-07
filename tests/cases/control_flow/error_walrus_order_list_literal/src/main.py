# PEP 572's `[y := f(x), y**2]` is refused: list elements have no fixed order
# (docs/LANGUAGE_FEATURES.md "Walrus order").
from tpy import int32


def f(x: int32) -> int32:
    return x + 1


def main() -> None:
    x = 2
    # The second element reads the `y` the first assigns.
    print([y := f(x), y**2])  # tpyc: error(/'y' is assigned with ':=' and used in the same statement/)


main()
