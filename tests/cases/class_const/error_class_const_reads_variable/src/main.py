# A class constant's initializer reads only literals and earlier Finals: a
# module variable is refused.
# Restriction: LANGUAGE_FEATURES.md "Class-Level Final and ClassVar" (initializer reads).
from typing import Final

x = 1


class C:
    K: Final = x + 1  # tpyc: error(/'x' is not a Final constant/)


print(C.K)
