# A bare `Final` deduces `list[int32]` from its value, which a Final does not
# support: the spelled twin's refusal.
# Restriction: LANGUAGE_FEATURES.md "Final Constants", Restrictions (v1) (supported types).
from typing import Final

L: Final = [1, 2]  # tpyc: error(/Final\[list\[int32\]\] is not supported/)
print(L)
