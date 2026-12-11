# A user alias of float is not callable (CPython raises TypeError); only
# the tpy package's own float64 is (BUGS.md#tpy-float64-alias-callable).
type F = float


def main() -> None:
    print(F(2))  # tpyc: error(/Type alias 'F' is not callable.*from builtins import float as F/)


main()
