# A module attribute read (`dep.LIMIT`) is a member read, no constant leaf,
# even of another module's Final.
# Restriction: LANGUAGE_FEATURES.md "Final Constants", Restrictions (v1) (no member read).
from typing import Final

import dep

X: Final = dep.LIMIT + 1  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
