# An import rebinding a module's own `type` alias named `Final` is refused
# (BUGS.md#import-rebinds-module-name-refused).
from tpy import int32

type Final = int32
rebound: Final = 7

from typing import Final  # tpyc: error(/'from typing import Final' \(line 8\) rebinds 'Final', which line 5 binds to its type alias/)

LATE: Final[str] = "word"


def main() -> None:
    print(rebound, LATE)


main()
