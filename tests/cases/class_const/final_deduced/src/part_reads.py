# What a constant's initializer reads: literals, callees and earlier
# constants, decided on the binding the read resolves to.
from typing import ClassVar, Final

from part_consts import STEP

# `__name__` is a constant the compiler declares before every statement.
MODULE: Final = __name__  # tpyc: ok


class Shadowing:
    # A class constant shadows the imported STEP for the rest of the body.
    STEP: Final = 3
    NEXT: Final = STEP + 1  # tpyc: ok
    NAME: Final = __name__  # tpyc: ok


class Mixed:
    F: Final = 2
    V: ClassVar = 3
    # A ClassVar reads an earlier ClassVar and an earlier Final.
    Y: ClassVar = V + F + 1  # tpyc: ok


def main() -> None:
    print("reads import shadow:", STEP, Shadowing.NEXT)
    print("reads name:", MODULE == Shadowing.NAME, MODULE)
    print("reads classvar:", Mixed.Y)
