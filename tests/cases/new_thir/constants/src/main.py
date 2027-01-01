# Constants keep their names: each `Final` of a module is one C++ constant, read by its name.
from typing import Final
from tpy import *
import part_imports
import part_calls
import part_classes
# Before the other half, which CPython could not import first.
import part_cycle_a
import part_cycle_b
import part_defaults
import part_hidden
import part_order
import part_star
import part_unused

BASE: Final[int32] = 3
# Worked out of others, never folded.
TWICE: Final[int32] = BASE * 2 + 1
NEGATIVE: Final = -BASE
WIDE: Final[int64] = BASE
SMALL: Final[int8] = 5
LOWEST: Final[int32] = -2147483648
NAME: Final[str] = "abc"
ALIAS: Final = NAME
VIEW: Final[StrView] = "view"
ZERO_BYTE: Final = "x\0y"
# An `int` has no C++ constant that the compiler works out.
BIG: Final[int] = 100000000000000000000000
BIGGER: Final[int] = BIG + BASE
IS_BIG: Final[bool] = BIG > 5
RATE: Final[float] = 3
HALF: Final[float] = 7 / 2
SHARE: Final[float] = BASE / 2
FLOAT: Final[float] = BASE
OF_BIG: Final[float] = BIG
WHOLE: Final[float] = RATE * 2.5 // 2.0
TRUNCATED: Final[int32] = int32(RATE)
# The compiler works out the first, and not the other, which is of an `int`.
SHORTER: Final[int8] = int8(BASE)
LITTLE: Final[int] = BASE
FITTED: Final[int32] = int32(LITTLE)
ON: Final = True
EITHER: Final[bool] = ON and BASE < 5 or not ON
# A text is compared by a function of the library.
SAME: Final[bool] = NAME == "abc"
LATER: Final[bool] = ON and VIEW > NAME
# C has macros of these names.
EOF: Final[int32] = 3
NULL: Final = NAME
started = BASE + 1


def numbers() -> None:
    print("base", BASE)
    print("twice", TWICE)
    print("negative", NEGATIVE)
    print("wide", WIDE)
    print("small", SMALL == 5)
    print("lowest", LOWEST)
    print("big", BIG)
    print("bigger", BIGGER)
    print("rate", RATE + 0.5)
    print("half", HALF)
    print("share", SHARE)
    print("float", FLOAT + 0.5)
    print("of_big", OF_BIG + 0.5)
    print("whole", WHOLE)
    print("truncated", TRUNCATED)
    print("shorter", SHORTER == 3)
    print("fitted", FITTED)


def others() -> None:
    print("name", NAME)
    print("alias", ALIAS)
    print("view", VIEW)
    print("zero_byte", ZERO_BYTE == "x")
    print("is_big", IS_BIG)
    print("on", ON)
    print("either", EITHER)
    print("same", SAME)
    print("later", LATER)
    print("eof", EOF)
    print("null", NULL)


def used(n: int32) -> int32:
    # A chain reads it in two places; a loop has it as its end.
    if 0 < BASE < n and NAME == "abc":
        n += TWICE
    for i in range(0, BASE):
        n += i // BASE + i
    return n


def counted() -> None:
    # Nothing is copied of an `int` but what the loop counts in.
    for i in range(BIG, BIGGER, LITTLE):
        print("counted", i)
    for i in range(BIGGER, BIG, -1):
        print("down", i)


class Reader:
    n: int32

    def __init__(self) -> None:
        self.n = BASE

    def up(self) -> int32:
        self.n += BASE
        return self.n


def main() -> None:
    numbers()
    others()
    print("used", used(4))
    counted()
    r = Reader()
    r.up()
    print("method", r.up())
    part_imports.main()
    part_calls.main()
    part_classes.main()
    part_cycle_b.main()
    part_defaults.main()
    part_hidden.main()
    part_order.main()
    part_star.main()


print("module", started)
main()
