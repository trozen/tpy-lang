# A Final tuple default filled at a call whose scope binds the tuple's
# name to something else is read through its defining module: the default's
# PAIR, never the caller's.
from typing import Final
from tpy import int32
from defs import ft

PAIR: Final[tuple[int32, int32]] = (1, 1)


def run() -> None:
    print("tuple shadowed", ft(c=9), ft(PAIR, 9))  # tpyc: ok
    print("tuple shadowed own", PAIR[0])
