# What fields and the variables of a class start with: constants by name.
from typing import ClassVar, Final
from tpy import *

BASE: Final[int32] = 3
WHOLE: Final[int] = 40
BIG: Final[int] = 100000000000000000000000
NAME: Final = "name, long enough for the heap"
RATE: Final[float] = 2.5
ON: Final = True


class Item:
    n: int32 = BASE
    wide: int64 = BASE
    said: int64 = int64(BASE)
    share: float = BASE
    big: int = BIG
    name: str = NAME
    on: bool = ON
    # Written as their value: sema keeps no name here, and the last two would be converted for
    # every object.
    less: int32 = -BASE
    small: int8 = BASE
    few: int32 = WHOLE
    some: float = WHOLE

    def change(self) -> None:
        self.n += 1
        self.big += 1
        self.name += "!"


class Totals:
    # Of the class itself, of the module, and worked out of both.
    STEP: Final[int32] = BASE + 1
    NEXT: Final[int32] = STEP * 2 + BASE
    FLOAT: Final[float] = WHOLE
    LESS: Final[float] = -BASE
    CUT: Final[int32] = int32(RATE)
    MORE: Final[int] = BIG + WHOLE
    LABEL: Final = NAME
    # It starts with what the one before it starts with.
    count: ClassVar[int32] = NEXT
    again: ClassVar[int32] = count + 1
    share: ClassVar[float] = BASE
    big: ClassVar[int] = MORE


class Answers:
    # Comparisons and logic, of numbers, an `int` and texts.
    LOW: Final[bool] = BASE < 5
    BOTH: Final[bool] = LOW and not ON
    HUGE: Final[bool] = BIG > WHOLE
    SAME: Final[bool] = NAME == "abc"
    either: ClassVar[bool] = BOTH or BASE == 3
    other: ClassVar[bool] = NAME != "abc" and HUGE


def fields() -> None:
    a = Item()
    a.change()
    print("changed", a.n)
    print("changed", a.big)
    print("changed", a.name)
    # Another object starts with the constants again.
    b = Item()
    print("n", b.n)
    print("wide", b.wide + b.said)
    print("share", b.share + 0.5)
    print("big", b.big)
    print("name", b.name)
    print("on", b.on)
    print("less", b.less)
    print("small", b.small == 3)
    print("few", b.few)
    print("some", b.some + 0.5)


def variables() -> None:
    print("STEP", Totals.STEP)
    print("NEXT", Totals.NEXT)
    print("FLOAT", Totals.FLOAT + 0.5)
    print("LESS", Totals.LESS + 0.5)
    print("CUT", Totals.CUT)
    print("MORE", Totals.MORE)
    print("LABEL", Totals.LABEL)
    Totals.count = 50
    Totals.big += 1
    print("count", Totals.count)
    print("again", Totals.again)
    print("share", Totals.share + 0.5)
    print("big", Totals.big)
    print("MORE", Totals.MORE)


def answers() -> None:
    print("LOW", Answers.LOW)
    print("BOTH", Answers.BOTH)
    print("HUGE", Answers.HUGE)
    print("SAME", Answers.SAME)
    print("either", Answers.either)
    print("other", Answers.other)
    Answers.either = Answers.SAME
    print("either", Answers.either)


def main() -> None:
    fields()
    variables()
    answers()
