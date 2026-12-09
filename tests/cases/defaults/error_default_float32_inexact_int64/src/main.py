# A float32 of an int64 past float32's precision whose direct rounding differs
# from rounding through a double is no constant: an int's conversion goes
# through a double, a fixed-width int's does not.
from tpy import float32, int64


def f(x: float32 = float32(int64(1152921573326323713))) -> float32:  # tpyc: error(/must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
