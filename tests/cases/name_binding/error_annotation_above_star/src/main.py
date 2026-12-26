# A signature is read where it stands: `list` there is the builtin, and the star
# below takes the name over, so it is refused instead of meaning the star's class.
from tpy import int32


def total(xs: list[int32]) -> int32:  # tpyc: error(/'list' is read here as 'builtins.list', but 'from supply import \*' \(line 10\) binds it to 'supply.list'$/)
    return xs[0]


from supply import *


def main() -> None:
    print(total([1, 2]))


main()
