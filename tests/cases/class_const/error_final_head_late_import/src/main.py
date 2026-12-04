# A constant whose head is imported only after it is refused: CPython raises
# NameError there.
from typing import Final

K: Final[int] = int32(2)  # tpyc: error(/'int32' is imported only after this constant, on line 6/)
from tpy import int32

print(K)
