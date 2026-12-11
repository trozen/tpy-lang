# Type arguments on a non-generic recursive alias are refused.
from tpy import int32

type X = int32 | list[X]


def main() -> None:
    x: X[int32] = 1  # tpyc: error(/Type alias 'X' is not generic, but type arguments were provided/)
    print(x)


main()
