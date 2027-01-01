# Constants that other modules use.
from typing import Final
from tpy import *

METER: Final[int32] = 1000
INCH: Final[int32] = METER // 39
UNIT: Final = "mm"


class Box:
    SIDE: Final[int32] = METER * 2
