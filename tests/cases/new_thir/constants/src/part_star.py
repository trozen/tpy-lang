# Constants of other modules, by star imports: each place reads the one of the other module.
from tpy import *
from units import *
from units.lengths import *


def taken(n: int32 = INCH, s: str = UNIT) -> int32:
    print("default", s)
    return n + METER


class Rope:
    length: int32 = METER
    knots: int32 = Box.SIDE

    def cut(self, by: int32 = INCH) -> int32:
        self.length -= by + SHORT
        return self.length


def hidden() -> int32:
    # A local of the function, which the module's star import has nothing to do with.
    INCH = 1
    INCH += METER
    return INCH


def main() -> None:
    print("body", METER + INCH)
    n = taken()
    print("default", n)
    r = Rope()
    print("method", r.cut())
    print("field", r.length + r.knots)
    print("hidden", hidden())
