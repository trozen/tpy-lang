# A default is a compile-time constant (LANGUAGE_FEATURES "Default parameter
# and field values"): a constructor of a float Final into an int class does not fold.
from typing import Final
from tpy import int32

F: Final[float] = 2.9


def q(y: float = int32(F)) -> None:  # tpyc: error(/Default parameter value must be a constant expression/)
    print(y)


def main() -> None:
    q()


main()
