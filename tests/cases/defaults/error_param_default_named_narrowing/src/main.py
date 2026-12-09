# A Final read at a narrower slot is its value only where the slot holds it:
# 200 is no int8.
from typing import Final
from tpy import int8, int32

BIG: Final[int32] = 200


def h(x: int8 = BIG) -> None:  # tpyc: error(/Default parameter value must be a constant expression/)
    print(x)


def main() -> None:
    h()


main()
