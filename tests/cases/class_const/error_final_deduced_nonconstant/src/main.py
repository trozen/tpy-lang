# A deduced Final's value reads only literals and earlier Finals: a plain
# module variable is refused.
# Restriction: LANGUAGE_FEATURES.md "Final Constants" (initializer must be a compile-time constant).
from typing import Final

x = 1
X: Final = x + 1  # tpyc: error(/requires a compile-time constant initializer; 'x' is not a Final constant/)
print(X)
