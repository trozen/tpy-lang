# A constant between two imports of one local name reads the first (refused).
# Rule: docs/LANGUAGE_FEATURES.md, Final Constants: a head name's binding.
from typing import Final

from tpy import int32 as conv
K: Final[float] = conv(3.75)  # tpyc: error(/'conv' is bound by the import of 'tpy.int32' on line 5 before this constant/)
from builtins import float as conv

print(K)
