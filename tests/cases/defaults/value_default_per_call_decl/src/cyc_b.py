# The peer of an import cycle: its class constant is read by the defaults
# of `cyc_a`, which it imports back.
from typing import Final
from tpy import ValueType, int64
import cyc_a


class Pt(ValueType):
    ORIGIN: Final[int64] = 3
    x: int64
    y: int64

    def __init__(self, x: int64, y: int64) -> None:
        self.x = x
        self.y = y


def doubled_area() -> int64:
    return 2 * cyc_a.area()
