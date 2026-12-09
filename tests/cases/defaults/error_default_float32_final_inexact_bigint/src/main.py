# A Final float32 built from an int whose two roundings differ has no folded
# value, so a default computing from it is no constant (the int64 source of
# error_default_float32_final_inexact, here an int).
from typing import Final
from tpy import float32

F: Final[float32] = int(1152921573326323713)


def f(x: float32 = -F) -> float32:  # tpyc: error(/must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
