# A class constant read through an instance (`C().K`) is a member read, no
# constant leaf.
# Restriction: LANGUAGE_FEATURES.md "Final Constants", Restrictions (v1) (no member read).
from typing import Final


class C:
    K: Final = 1


X: Final = C().K + 1  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
