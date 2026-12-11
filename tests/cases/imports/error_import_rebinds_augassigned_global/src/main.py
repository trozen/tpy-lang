# An import over a global whose source updates the name by `+=` is refused:
# the update binds the name for certain (BUGS.md#import-rebinds-module-name-refused).
X: int = 1
from source import *  # tpyc: error(/'from source import \*' \(line 4\) rebinds 'X', which line 3 binds to its assignment/)


def main() -> None:
    print(X)


main()
