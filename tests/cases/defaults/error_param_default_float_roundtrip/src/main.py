# A default is a compile-time constant (LANGUAGE_FEATURES "Default parameter
# and field values"): an int constructor of a float does not fold.
from typing import Final
from tpy import int64

K: Final[int64] = 9007199254740993


def f(x: int64 = int64(float(K))) -> int64:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
