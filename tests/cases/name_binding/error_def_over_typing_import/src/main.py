# A `def` of a name an explicit import from `typing` defines is refused as
# any other import's: the implicit stdlib modules are no exception.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from typing import cast


def cast(x: int) -> int:  # tpyc: error(/'cast' is already defined by 'from typing import cast' on line 4/)
    return x


print(cast(3))
