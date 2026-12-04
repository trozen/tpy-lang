# An `assert` test's walrus runs whenever the assert does, so a constant
# reading its target after it is refused (LANGUAGE_FEATURES.md, source order).
from typing import Final
from builtins import float as conv

assert (conv := float), "m"
K: Final = conv(2)  # tpyc: error(/'conv' is bound by the assignment on line 6 before this constant/)
print(K)
