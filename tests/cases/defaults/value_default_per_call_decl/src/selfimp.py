# A module importing itself: a default reading a class and its constant
# through its own name finds them bound above the def, as CPython does
# there.
from typing import Final
from tpy import ValueType, int64
import selfimp


class Step(ValueType):
    BASE: Final[int64] = 7
    n: int64

    def __init__(self, n: int64) -> None:
        self.n = n


# bound above: CPython reads both at the def
def stepped(s: Step = selfimp.Step(selfimp.Step.BASE)) -> int64:  # tpyc: ok
    return s.n


def main() -> None:
    print("self", stepped(), stepped(Step(1)))
