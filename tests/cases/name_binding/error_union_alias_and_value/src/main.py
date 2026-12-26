# `A | B` over a `type` alias and a value is an `|` of values, here a call of
# `__ror__`: never a type alias, though both names are builtin types.
from typing import Any
from supply import *


class Flags:
    def __ror__(self, other: Any) -> int:
        print("ror")
        return 9


bytes = Flags()
either = str | bytes  # tpyc: error(/'bytes' on line 14 is read as a type, but the assignment on line 13 binds it/)


def main() -> None:
    print("done")


main()
