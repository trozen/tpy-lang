# A Final bound to a C/C++ global is no compile-time constant another Final
# may read.
from typing import Final

from tpy import int32
from tpy.extern import native_global

N: Final[int32] = native_global("INT_MAX")
K: Final[int32] = N + 1  # tpyc: error(/'N' is a native constant, whose value is not known/)
print(K)
