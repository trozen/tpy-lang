# A type parameter shadows an imported name: `T` below is the parameter,
# not the `Final` imported as `T`, which still spells a bare Final. A
# module's own `type` alias shadows a star-imported `Final` the same way,
# from its statement on (a later import rebinding it is refused:
# error_final_alias_import_rebind).
from typing import *
from typing import Final as T

from tpy import int32

LIMIT: T = 4  # tpyc: type(int32)

# Before the alias, `Final` is still the star-imported wrapper.
EARLY: Final[int32] = 5  # tpyc: type(int32)
EARLY_BARE: Final = 6  # tpyc: type(int32)

type Final = int32
# `Final` is the alias here: a plain int32 global, which a later statement
# may assign.
rebound: Final = 7  # tpyc: type(int32)
rebound = 9


def ident[T](x: T) -> T:  # tpyc: ok
    return x


def main() -> None:
    print("alias:", ident(LIMIT), ident("s"), rebound, EARLY)
    print("alias bare:", EARLY_BARE)
