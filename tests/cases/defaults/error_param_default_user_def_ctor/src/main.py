# A default is a compile-time constant (LANGUAGE_FEATURES "Default parameter
# and field values"): a module function named `int64` is a call, refused.
from tpy import int32


def int64(v: int32) -> int32:
    return v


def g(x: int32 = int64(4)) -> None:  # tpyc: error(/Default parameter value must be a constant expression/)
    print(x)


def main() -> None:
    g()


main()
