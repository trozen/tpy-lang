# Defines what the cycle relays, one name over a builtin.
from tpy import int32
import aread


class Cell:
    def __init__(self, n: int32) -> None:
        self.n = n


type Cells = list[Cell]


def len(s: str) -> int32:
    return 42


def again() -> None:
    aread.main()
