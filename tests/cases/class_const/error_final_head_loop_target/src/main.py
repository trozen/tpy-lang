# A constant's head that a module-level loop may rebind is refused: CPython
# calls the loop's last value there.
from typing import Final

from tpy import int32

for int32 in [1, 2]:
    pass
K: Final[int] = int32(2)  # tpyc: error(/'int32' may be rebound before this constant by the block on line 7/)
print(K)
