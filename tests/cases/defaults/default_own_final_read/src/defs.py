# The Finals the other modules read through an import.
from typing import Final
from tpy import int32

N: Final[int32] = 5
K: Final[int32] = 6


class Cls:
    N: Final[int32] = 8


# Not Final: `bump` rebinds it; an importer declares the name Final later.
v: int32 = 7


class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0


counter = Counter()


def bump() -> Counter:
    global v
    v = 9
    return counter
