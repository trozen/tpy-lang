# A Final float32 built from an int64 whose two roundings differ has no folded
# value, so a default computing from it is no constant.
from typing import Final
from tpy import float32, int64

F: Final[float32] = int64(1152921573326323713)


def f(x: float32 = -F) -> float32:  # tpyc: error(/must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
