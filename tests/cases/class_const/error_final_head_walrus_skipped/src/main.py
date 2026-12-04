# A walrus in an operand that may be skipped may rebind its target: a
# constant reading that name after it is refused (CPython skips it here and
# calls float), with the assignment named as a possible rebinding.
from typing import Final
from builtins import float as conv

y = False and (conv := True)
K: Final = conv(2)  # tpyc: error(/'conv' may be rebound before this constant by the assignment on line 7/)
print(K)
