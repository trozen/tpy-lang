# An imported tuple constant a sibling's defaults read.
from typing import Final
from tpy import int32

PAIR: Final[tuple[int32, int32]] = (3, 4)
NAMES: Final[tuple[str, int32]] = ("n", 1)
# A plain (non-Final) module tuple, rebound after its first binding: the
# test reads it after the rebind.
mut: tuple[int32, int32] = (1, 2)
mut = (5, 6)
