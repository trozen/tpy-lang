# An import rebinding a `type` alias named as a module is refused
# (BUGS.md#import-rebinds-module-name-refused).
import typing as t

from tpy import int32

type t = int32
q_rebound: t = 14

import typing as t  # tpyc: error(/'import typing as t' \(line 10\) rebinds 't', which line 7 binds to its type alias/)

Q_LATE: t.Final[str] = "late"


def main() -> None:
    print(q_rebound, Q_LATE)


main()
