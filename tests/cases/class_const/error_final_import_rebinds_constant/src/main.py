# An import rebinding a module Final after a constant read it is refused
# (BUGS.md#import-rebinds-module-name-refused).
from typing import Final

XS: Final = 3
KX: Final = XS
from consts import STEP as XS  # tpyc: error(/'from consts import STEP as XS' \(line 7\) rebinds 'XS', which line 5 binds to its assignment/)


def main() -> None:
    print(KX, XS)


main()
