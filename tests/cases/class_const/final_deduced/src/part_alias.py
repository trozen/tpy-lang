# A type parameter shadows an imported name: `T` below is the parameter,
# not the `Final` imported as `T`, which still spells a bare Final. A
# module's own `type` alias shadows an imported `Final` the same way, from
# its statement on, and an alias named as the module shadows a qualified
# `t.Final` / `t.ClassVar` the same way (a later import rebinding either is
# refused: error_final_alias_import_rebind, error_final_module_alias_import_rebind).
import typing as t
from typing import Final
from typing import Final as T

from tpy import int32

LIMIT: T = 4  # tpyc: type(int32)

# Before the alias, `Final` is still the imported wrapper.
EARLY: Final[int32] = 5  # tpyc: type(int32)
EARLY_BARE: Final = 6  # tpyc: type(int32)

type Final = int32
# `Final` is the alias here: a plain int32 global, which a later statement
# may assign.
rebound: Final = 7  # tpyc: type(int32)
rebound = 9

# Before the alias named `t`, `t.Final` and `t.ClassVar` are the wrappers.
Q_EARLY: t.Final[int32] = 11  # tpyc: type(int32)
Q_EARLY_BARE: t.Final = 12  # tpyc: type(int32)


class QEarly:
    N: t.ClassVar[int32] = 13


type t = int32
# `t` is the alias here.
q_rebound: t = 14  # tpyc: type(int32)
q_rebound = 15


def ident[T](x: T) -> T:  # tpyc: ok
    return x


def main() -> None:
    print("alias:", ident(LIMIT), ident("s"), rebound, EARLY)
    print("alias bare:", EARLY_BARE)
    print("alias qualified:", Q_EARLY, Q_EARLY_BARE, QEarly.N, q_rebound)
