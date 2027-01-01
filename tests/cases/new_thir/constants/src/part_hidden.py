# A class with a constant that has the name of one outside: above it the name means the other one,
# below it the class's own. The methods of the class always get the one outside.
from typing import ClassVar, Final
from tpy import *
from units import METER

BASE: Final[int32] = 5


class Own:
    first: int32 = BASE
    said: int64 = int64(BASE)
    above: Final[int32] = BASE + 1
    counted: ClassVar[int32] = BASE
    BASE: Final[int32] = 6
    second: int32 = BASE
    said_again: int64 = int64(BASE)
    below: Final[int32] = BASE + 10
    counted_again: ClassVar[int32] = BASE

    def outside(self) -> int32:
        return BASE * 100 + self.BASE


class Imported:
    first: int32 = METER
    METER: Final[int32] = 7
    second: int32 = METER
    below: Final[int32] = METER + 1

    def outside(self) -> int32:
        return METER + self.METER


def main() -> None:
    a = Own()
    print("module", a.first)
    print("module", a.said)
    print("module", Own.above)
    print("module", Own.counted)
    print("own", a.second)
    print("own", a.said_again)
    print("own", Own.below)
    print("own", Own.counted_again)
    print("method", a.outside())
    b = Imported()
    print("imported", b.first)
    print("own", b.second)
    print("own", Imported.below)
    print("method", b.outside())
