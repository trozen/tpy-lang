# Two imports of different names under one local name: a constant between
# them reads the first, which TPy does not resolve the name to.
from typing import Final

from tpy import int32 as conv
K: Final[float] = conv(3.75)  # tpyc: error(/'conv' is bound by the import of 'tpy.int32' on line 5 before this constant/)
from builtins import float as conv

print(K)
