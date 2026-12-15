# `list` assigned later in the function makes it a local, so the earlier
# `list()` reads it before it is bound (CPython: UnboundLocalError).
from tpy import int32


def f() -> int32:
    xs: list[int32] = list()  # tpyc: error(/'list' is read before it is bound/)
    list = 3
    return len(xs) + list


def main() -> None:
    print(f())


main()
