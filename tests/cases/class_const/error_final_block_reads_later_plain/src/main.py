# A Final in a module-level block reads only the Finals declared before it:
# CPython has not bound X yet when the block runs.
from typing import Final

from tpy import int32

if True:
    A: Final[int32] = X  # tpyc: error(/Final variable 'A' requires a compile-time constant initializer/)
X: Final[int32] = 2
print(A)
