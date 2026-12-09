# A float32 of an int literal whose rounding through a double differs from
# its direct rounding is no constant (the exact 1152922604118474752 folds).
from tpy import float32


def f(x: float32 = float32(1152921573326323713)) -> float32:  # tpyc: error(/must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
