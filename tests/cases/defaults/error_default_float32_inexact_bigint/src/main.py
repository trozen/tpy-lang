# A float32 of an int whose rounding through a double differs from the direct
# rounding a fixed-width int takes is no constant.
from tpy import float32


def f(x: float32 = float32(int(1152921573326323713))) -> float32:  # tpyc: error(/must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
