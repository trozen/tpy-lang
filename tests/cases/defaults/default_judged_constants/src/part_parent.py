# A parent dataclass whose defaults a child in another module inherits,
# and constants other modules' defaults read.
from dataclasses import dataclass
from typing import Final
from tpy import int32, int64
from tpy import int64 as wide

PAIR: Final[tuple[int32, int32]] = (3, 4)
MS: Final[str] = "ms"


@dataclass
class Parent:
    p: int64 = wide(3)  # tpyc: ok
    q: int64 = -int64(4)  # tpyc: ok
    # The child's `__init__` (another module) takes it as its argument
    # would be passed: the float of the int32, never converted back.
    f: float = int32(2147483647)  # tpyc: ok
