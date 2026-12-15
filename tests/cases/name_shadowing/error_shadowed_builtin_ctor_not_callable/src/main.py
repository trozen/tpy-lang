# A local `list` bound to an int shadows the builtin, so `list()` calls
# the int (CPython: TypeError), never builds an empty list.
from tpy import int32


def f() -> int32:
    list = 5
    xs: list[int32] = list()  # tpyc: error(/'list' is not callable/)
    return len(xs)


def main() -> None:
    print(f())


main()
