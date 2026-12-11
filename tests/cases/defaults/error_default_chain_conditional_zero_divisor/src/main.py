# A conditional over a chained comparison known to hold runs its first
# arm: a known zero divisor there is refused (CPython raises
# ZeroDivisionError at the def).
from typing import Final
from tpy import int32

zero: Final[int32] = 0


def f(x: int32 = 5 // zero if 1 < 2 < 3 else 7) -> int32:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


def main() -> None:
    print(f(11))


main()
