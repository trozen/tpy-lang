# A default is a compile-time constant (LANGUAGE_FEATURES "Default parameter
# and field values"): an int constructor of a float Final does not fold.
from typing import Final

K: Final[float] = 2.9


def f(x: int = int(K)) -> int:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
