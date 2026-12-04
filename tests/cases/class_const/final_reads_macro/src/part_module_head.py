# A class body's annotation-only field binds no name (as in CPython): a
# class constant's module-qualified head named like it reads the module.
from typing import Final

from tpy import int32

import read_macros


class C:
    read_macros: int32
    # The subject: `read_macros` is the module, the field has no value.
    X: Final[int32] = read_macros.is_binop(1)  # tpyc: ok

    def __init__(self) -> None:
        self.read_macros = 2


def main() -> None:
    print("annotation-only:", C.X, C().read_macros)
