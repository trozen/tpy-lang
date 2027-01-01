# Constants of other modules, by every way to name them.
from tpy import *
import units
import units.lengths
import units.lengths as lengths
from units import METER, SHORT
from units.lengths import INCH, UNIT as MM


def read() -> None:
    print("from a package", METER + SHORT)
    print("package.name", units.METER + units.SHORT)
    print("package.module.name", units.lengths.INCH)
    print("module as", lengths.METER)
    print("from", INCH)
    print("from as", MM)


def hidden(METER: int32) -> int32:
    # A parameter and a local hide the names of the module.
    INCH = METER + 1
    INCH += 1
    return INCH


class Ruler:
    def length(self, METER: int32) -> int32:
        return METER + INCH


def main() -> None:
    read()
    print("hidden", hidden(5))
    print("hidden", Ruler().length(5))
