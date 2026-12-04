# An imported variable read in a call macro's argument is refused as a
# cross-module read.
from typing import Final

from tpy import int32

from counter_source import counter
from shape_macro import is_binop

K: Final[int32] = is_binop(counter + 1)  # tpyc: error(/cross-module Final references are not yet supported \('counter' is imported from 'counter_source'\)/)
print(K)
