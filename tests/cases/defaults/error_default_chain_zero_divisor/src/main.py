# A chained comparison whose evaluated prefix is known to hold evaluates its
# next operand: a known zero divisor there is refused as in the first pair
# (CPython raises ZeroDivisionError at the def).
from typing import Final
from tpy import int32

zero: Final[int32] = 0


def f(x: bool = 1 < 2 < 5 // zero) -> bool:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


def main() -> None:
    print(f(True))


main()
