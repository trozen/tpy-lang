# A module binding `_` to an int constant (through an aliased `Final`)
# binds a value, never a type: `_` stays a hole in its annotations.
from typing import Final as F

from tpy import int32

_: F[int32] = 3


def main() -> None:
    xs: list[_] = [1, 2]  # tpyc: type(/list\[int32\]/)
    xs.append(3)
    print("underscore int:", _, xs)
