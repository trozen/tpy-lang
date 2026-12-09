# An `int` Final at an int8 slot is its value where int8 holds it: 200 is
# refused.
from typing import Final
from tpy import int8

K: Final[int] = 200


def f(x: int8 = K) -> None:  # tpyc: error(/Default parameter value must be a constant expression/)
    print(x)


def main() -> None:
    f()


main()
